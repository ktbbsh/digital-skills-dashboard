"""Reusable Shiny widgets and presentation for the dashboard."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import json
import math

import pandas as pd
from shiny import reactive, render, ui

T = ui.tags
PAGE_SIZE = 10
COLORS = {"green":"#2c725a", "rust":"#a74b2e", "rose":"#f2ddd4", "blue":"#426a83",
          "mist":"#dceaf1", "amber":"#f3e6cc", "gray":"#e4ebe7", "mint":"#dbece4"}
QUALITY_LABELS = ("Удовлетворенность","Качество материалов","Воспринимаемая полезность")


def number(value, digits=0):
    if value is None or pd.isna(value):
        return "—"
    return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")


def ratio(num, den, digits=1):
    return f"{number(100*num/den, digits)}%" if den else "—"


def fmt_day(value):
    return "—" if value is None or pd.isna(value) else pd.Timestamp(value).strftime("%d.%m.%Y")


def fmt_score(value):
    if value is None or pd.isna(value):
        return "—"
    return str(Decimal(str(value)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)).replace(".", ",")


def benchmark(value):
    if value is None or pd.isna(value):
        return "Нет данных", "empty"
    rounded = Decimal(str(value)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    if rounded < Decimal("4.20"):
        return "Риск / проблемная зона", "risk"
    if rounded < Decimal("4.50"):
        return "Зона внимания", "watch"
    if rounded < Decimal("4.80"):
        return "Хороший уровень", "good"
    return "Сильный уровень", "strong"


def text_note(text):
    return T.p(text, class_="note")


def blank(text="Нет данных за выбранный период."):
    return T.div(text, class_="empty-state", role="status")


def control(event, action, value, *body, **attrs):
    return T.button(*body, type="button", **{"data-event":event,"data-action":action,"data-value":str(value)}, **attrs)


def panel(title, subtitle, *content, cls=""):
    return T.section(T.header(T.h3(title), T.p(subtitle) if subtitle else None, class_="panel-head"),
                     *content, class_="panel "+cls)


def cell_count(num, base):
    return T.div(T.strong(ratio(num,base)),T.small(f"{number(num)} из {number(base)}" if base else "Нет базы"),class_="stack-value")


def chip(text, color="neutral"):
    return T.span(text, class_=f"chip {color}")


def metric(label, subtitle, value, base, color=""):
    return T.div(T.h3(label),T.div(subtitle,class_="metric-subtitle"),T.div(value,class_=f"metric-value {color}"),
                 T.div(base,class_="metric-base"),class_="metric")


def legend(items):
    return T.ul(*(T.li(T.span(style=f"background:{color}"),label) for label,color in items),class_="legend")


def hbar_row(label, pieces, total, meta=None):
    if not total:
        return T.div(T.div(label, T.small("Нет базы"),class_="bar-caption"), class_="bar-row")
    segments = []
    for caption, count, color, ink in pieces:
        if count:
            percent = 100*count/total
            tip = f"{caption}: {ratio(count,total)} ({number(count)} из {number(total)})"
            segments.append(T.span(ratio(count,total) if percent>=11 else None,
                                   style=f"width:{percent}%;background:{color};color:{ink}",title=tip,
                                   **{"aria-label":tip},tabindex="0"))
    label_text = ", ".join(f"{caption} {ratio(count,total)}" for caption,count,_,_ in pieces)
    return T.div(T.div(label,T.small(meta or f"n = {number(total)}"),class_="bar-caption"),
                 T.div(*segments, class_="stack-bars",role="group", **{"aria-label":label_text}),class_="bar-row")


def detail_bar(label, total, inactive, refund=None, *, action=None, active=False, limit=40):
    bars = [("Неактивность 14+", inactive, COLORS["rust"])]
    if refund is not None:
        bars.append(("Возвраты", refund, COLORS["blue"]))
    links = control(*action,label,class_="text-button") if action else T.strong(label)
    tracks=[]
    for title,count,color in bars:
        x=100*count/total if total else 0
        tracks.append(T.div(T.div(T.span(style=f"width:{min(x/limit*100,100):.3f}%;background:{color}"),class_="single-track"),
                            T.span(ratio(count,total)),class_="single-bar",title=title))
    return T.div(T.div(links,T.small(f"Начали: {number(total)}"),class_="horizontal-label"),
                 T.div(*tracks,class_="horizontal-tracks"),class_="horizontal-row selected" if active else "horizontal-row")


def axes(end):
    return T.div(*(T.span(f"{number(v)}%") for v in [0,end/4,end/2,3*end/4,end]),class_="axis")


def progress_chart(start, end, completions, total):
    dates = {}
    for day in completions:
        key = day.date().isoformat()
        dates[key] = dates.get(key,0)+1
    series = json.dumps({"start":start.date().isoformat(),"end":end.date().isoformat(),
                         "dates":dates,"total":total}, ensure_ascii=False)
    label = f"Динамика прохождения. Завершено {len(completions)} из {total} дисциплин"
    return T.div(T.canvas(class_="trajectory", **{"data-series":series, "aria-label":label}, role="img"),
                 T.div(class_="chart-tooltip",hidden=True),class_="canvas-wrap")


@dataclass(frozen=True)
class Column:
    label: str
    key: str
    display: object = None
    right: bool = False

    def node(self,row):
        return self.display(row) if self.display else row.get(self.key)


def configure_table(input, output, name, rows, columns, *, scope, on_select=None, selected=None):
    """Only current-page rows are rendered or sent to the client."""
    page = reactive.value(0)
    ordering = reactive.value(None)
    event_id = name+"_event"

    @reactive.effect
    def reset_page():
        scope()
        page.set(0)

    @reactive.calc
    def table_rows():
        data = rows()
        sort = ordering()
        if sort is None:
            return data
        key, reverse = sort

        def ordered(items):
            present = [r for r in items if r.get(key) is not None and not pd.isna(r[key])]
            missing = [r for r in items if r.get(key) is None or pd.isna(r[key])]
            return sorted(present,key=lambda r:r[key],reverse=reverse)+missing

        if any("parent" in row for row in data):
            parents = ordered([row for row in data if "parent" not in row])
            return [entry for parent in parents for entry in
                    [parent,*ordered([row for row in data if row.get("parent")==parent["id"]])]]
        return ordered(data)

    @reactive.calc
    def current():
        ordered = table_rows()
        total = len(ordered)
        current_page = max(0,min(page(),(total-1)//PAGE_SIZE))
        start = current_page*PAGE_SIZE
        return ordered[start:start+PAGE_SIZE],current_page,total

    @reactive.effect
    @reactive.event(input[event_id])
    def handle():
        command = input[event_id]()
        action = command.get("action")
        with reactive.isolate():
            _, current_page, total = current()
            if action=="move":
                direction = int(command["value"])
                page.set(max(0,min(current_page+direction,(total-1)//PAGE_SIZE)))
            elif action=="sort":
                key = command["value"]
                previous = ordering()
                ordering.set((key, not previous[1]) if previous and previous[0]==key else (key,False))
                page.set(0)
            elif action=="select" and on_select:
                on_select(command["value"])

    @output(id=name)
    @render.ui
    def paged_table():
        visible, current_page, total = current()
        if not total:
            return blank()
        order = ordering()
        selected_value = selected() if selected else None
        headers = []
        for col in columns:
            active = bool(order and order[0]==col.key)
            symbol = " ↓" if active and order[1] else " ↑" if active else ""
            headers.append(T.th(control(event_id,"sort",col.key,col.label,symbol,class_="sort-button"),
                                scope="col", class_="num" if col.right else "",
                                **{"aria-sort":("descending" if order[1] else "ascending") if active else "none"}))
        table_body = []
        for row in visible:
            cells = []
            for idx,col in enumerate(columns):
                content = col.node(row)
                if idx==0 and on_select and row.get("selectable",True):
                    attrs = {"aria-expanded":str(bool(row["expanded"])).lower()} if "expanded" in row else {}
                    content = control(event_id,"select",row["id"],content,class_="row-button",**attrs)
                cells.append(T.td(content,class_="num" if col.right else ""))
            row_cls = ("selected " if selected_value==row.get("id") else "") + row.get("row_class","")
            table_body.append(T.tr(*cells,class_=row_cls,**{"data-row-id":row.get("id","")}))
        start=current_page*PAGE_SIZE+1
        end=min((current_page+1)*PAGE_SIZE,total)
        pages=math.ceil(total/PAGE_SIZE)
        table = T.div(T.table(T.thead(T.tr(*headers)),T.tbody(*table_body),class_="data-table"),class_="table-scroll")
        return T.div(table,T.div(T.span(f"{number(start)}–{number(end)} из {number(total)}",class_="page-count"),
                                 control(event_id,"move",-1,"←", class_="page-button",
                                         disabled=current_page==0,**{"aria-label":"Предыдущая страница"}),
                                 T.span(f"{current_page+1} / {pages}",class_="page-number"),
                                 control(event_id,"move",1,"→",class_="page-button",
                                         disabled=current_page+1>=pages,**{"aria-label":"Следующая страница"}),
                                 class_="pager"))

    return current
