"""Run with: python -m shiny run --launch-browser app.py"""

from pathlib import Path

import pandas as pd
from shiny import App, reactive, render, ui

from analytics import School, SCORE_NAMES, safe_div
from components import (
    T, COLORS, QUALITY_LABELS, Column, axes, benchmark, blank, cell_count, chip, configure_table,
    control, detail_bar, fmt_day, fmt_score, hbar_row, legend, metric, number, panel, progress_chart,
    ratio, text_note,
)

ROOT = Path(__file__).resolve().parent
DB = School(ROOT/"data")
TITLE = "Мониторинг качества и прохождения программ онлайн-школы цифровых навыков"
DEFAULT_PROGRAMS = ("103","203","304","401","503")
DEFAULT_QUALITY = "203"
LINES = DB.programs[["product_line_id","product_line"]].drop_duplicates().set_index("product_line_id").product_line.to_dict()
PROGRAMS = DB.programs.program_name.to_dict()
MODULES = DB.modules.module_name.to_dict()
SIGNALS = {str(sid):row["сигнал"] for sid,row in DB.rules.items()}
OPEN = ""
START_DAY = DB.first.date()
LAST_DAY = DB.last.date()
QUALITY_START = pd.Timestamp("2026-10-01").date()
BASIS = "CR (общ.) = % возвратов + CR (собств.) + % зависших"

PORTFOLIO_COLUMNS = (
    ("completed","COR","Общая доходимость","base","positive"),
    ("churn","CR (общ.)","Общий отток","base","risk"),
    ("early_exits","CR (ран.)","Отчисления за 30 дней","early_base","risk"),
    ("voluntary","CR (собств.)","По собственному без возврата","base","risk"),
    ("refund","% возвратов","Выбытие с возвратом","base",""),
    ("hanging","% зависших","Числятся после срока","base","risk"),
)
PACE_COLUMNS = (
    ("earlier","Раньше срока",COLORS["green"],"white"),
    ("on_time","В срок",COLORS["mist"],"#426a83"),
    ("later","Позже срока",COLORS["amber"],"#745018"),
    ("exited","Выбыли",COLORS["rust"],"white"),
    ("hanging","Зависшие",COLORS["gray"],"#39574d"),
)


def period_inputs(prefix, first=START_DAY, single=False):
    return T.div(
        ui.input_radio_buttons(prefix+"_period_mode", "Период", {"range":"Диапазон","day":"Один день"},
                               selected="day" if single else "range", inline=True),
        ui.panel_conditional(f"input.{prefix}_period_mode === 'range'",
            ui.input_date_range(prefix+"_range",None,start=first,end=LAST_DAY,min=START_DAY,max=LAST_DAY,
                                language="ru",format="dd.mm.yyyy",weekstart=1,separator="–")),
        ui.panel_conditional(f"input.{prefix}_period_mode === 'day'",
            ui.input_date(prefix+"_day",None,value=LAST_DAY,min=START_DAY,max=LAST_DAY,
                          language="ru",format="dd.mm.yyyy",weekstart=1)),
        class_="period-control",
    )


def heading(text, description):
    return T.header(T.h2(text),T.p(description),class_="screen-head")


def toolbar(*items, cls=""):
    return T.section(*items,class_="filters "+cls,**{"aria-label":"Фильтры"})


def overview_ui():
    return ui.nav_panel(
        "Ключевые метрики программ",
        heading("Ключевые метрики программ","Доходимость, отток, возвраты и оценки выпускников по выбранным программам"),
        toolbar(
            ui.input_selectize("o_line","Линейка продуктов",{OPEN:"Все линейки",**LINES},width="100%"),
            ui.input_selectize("o_program","Программы",PROGRAMS,selected=list(DEFAULT_PROGRAMS),multiple=True,
                               options={"placeholder":"Все программы","plugins":["remove_button"]},width="100%"),
            period_inputs("o"), cls="overview-filters",
        ),
        ui.output_ui("overview_cards"),
        T.div(
            panel("Доходимость и общий отток",None,ui.output_ui("overview_chart")),
            panel("Сравнение программ","Откройте программу для разбора точек оттока",ui.output_ui("overview_table"),
                  text_note(BASIS),text_note("В CR (ран.) входят отчисления в первые 30 дней после выдачи доступа. База состоит из завершившихся 30-дневных окон.")),
            class_="columns overview-columns",
        ),
        value="overview",
    )


def quality_ui():
    return ui.nav_panel(
        "Мониторинг обучения и удержания",
        heading("Мониторинг обучения и удержания","Точки оттока, сроки прохождения и оценки дисциплин"),
        toolbar(
            ui.input_selectize("q_program","Программа",PROGRAMS,selected=DEFAULT_QUALITY,width="100%"),
            ui.input_selectize("q_module","Модуль",{OPEN:"Все модули",**{m:MODULES[m] for m in DB.by_program[DEFAULT_QUALITY]}},width="100%"),
            ui.panel_conditional("input.quality_mode === 'pace' && input.pace_mode === 'listener'",
                ui.input_selectize("q_learner","Слушатель и зачисление",{},options={"placeholder":"Выберите слушателя"},width="100%")),
            period_inputs("q",QUALITY_START),cls="quality-filters",
        ),
        ui.navset_pill(
            ui.nav_panel("Точки оттока",
                ui.output_ui("dropoff_cards"),
                T.div(
                    panel("Точки оттока по модулям","Доли среди начавших соответствующий модуль",ui.output_ui("module_chart"),
                          text_note("Включены начавшие этап с полным 14-дневным окном. Возврат отнесен к открытому этапу на дату оформления.")),
                    panel("Дисциплины модуля",None,ui.output_ui("discipline_context"),ui.output_ui("discipline_table"),
                          ui.output_ui("discipline_chart"),ui.input_action_button("go_quality","Промежуточное качество ›",class_="outline-button")),
                    class_="columns drop-columns",
                ),value="dropoff"),
            ui.nav_panel("Темп",
                ui.navset_pill(
                    ui.nav_panel("По программам и модулям",
                        T.div(
                            panel("Сроки прохождения и отток","Доли в зрелой базе программы или модуля",ui.output_ui("pace_chart"),
                                  text_note("Зависшие — этап остается открытым после исходного планового срока.")),
                            panel("Прохождение по срокам","Исходы, неактивность 14+ и медиана завершения",ui.output_ui("pace_table"),
                                  text_note("Выбыли — с возвратом или по собственному. Неактивность 14+ уже входит в число зависших. Медиана — среди завершивших этап.")),
                            class_="columns balanced-columns"),value="summary"),
                    ui.nav_panel("По слушателям",
                        T.div(
                            panel("Прохождение программы","Доля завершенных обязательных дисциплин",ui.output_ui("path_chart")),
                            panel("Как слушатель идет по срокам","План, прошедшие дни и результат по этапам",ui.output_ui("listener_table"),
                                  ui.output_ui("path_deal")),class_="columns balanced-columns"),value="listener"),
                    id="pace_mode",selected="summary"),
                value="pace"),
            ui.nav_panel("Промежуточное качество",
                T.div(
                    panel("Средние оценки по модулям","Шкала от 1 до 5",ui.output_ui("quality_chart"),
                          text_note("Оценки собираются в дисциплинах и объединяются в модулях по всем валидным ответам."),
                          T.details(T.summary("Бенчмарки"),T.ul(
                              T.li("До 4,20 — риск / проблемная зона"),T.li("4,20–4,49 — зона внимания"),
                              T.li("4,50–4,79 — хороший уровень"),T.li("4,80–5,00 — сильный уровень")))),
                    panel("Оценки по дисциплинам","Раскройте модуль, чтобы посмотреть оценки его дисциплин",ui.output_ui("quality_table")),
                    class_="columns balanced-columns",
                ),value="ratings"),
            id="quality_mode",selected="dropoff",
        ),value="quality",
    )


def deals_ui():
    return ui.nav_panel(
        "Проблемные сделки слушателей",
        heading("Проблемные сделки слушателей","Активные статусы на последний день выбранного периода"),
        toolbar(
            ui.input_selectize("d_line","Линейка продуктов",{OPEN:"Все линейки",**LINES},width="100%"),
            ui.input_selectize("d_program","Программа",{OPEN:"Все программы",**PROGRAMS},width="100%"),
            ui.input_selectize("d_module","Модуль",{OPEN:"Все модули"},width="100%"),
            ui.input_selectize("d_learner","Слушатель",{OPEN:"Все слушатели"},width="100%"),
            ui.input_selectize("d_deal","Сделка",{OPEN:"Все сделки"},width="100%"),
            ui.input_selectize("d_status","Статус",SIGNALS,multiple=True,
                               options={"placeholder":"Все статусы","plugins":["remove_button"]},width="100%"),
            period_inputs("d",single=True),cls="deals-filters"),
        T.div(
            panel("Реестр сделок",None,ui.output_ui("registry_count"),ui.output_ui("deals_table")),
            T.div(panel("Статусы и пороги",None,ui.output_ui("signal_thresholds")),
                  panel("Карточка сделки",None,ui.output_ui("deal_detail")),class_="support-aside"),
            class_="columns deal-columns",
        ),value="deals",
    )


app_ui = ui.page_fluid(
    T.head(T.link(rel="stylesheet",href="dashboard.css"),T.script(src="dashboard.js",defer=True)),
    T.a("К содержанию",href="#dashboard",class_="skip-link"),
    T.header(T.div(T.h1(TITLE),ui.output_ui("role_label"),class_="masthead-inner"),class_="masthead"),
    T.main(ui.navset_tab(overview_ui(),quality_ui(),deals_ui(),id="screen",selected="overview"),
           id="dashboard",class_="dashboard"),
    T.footer("Синтетические данные · 2026",class_="footer"),
    title=TITLE,lang="ru",
)


def read_period(input, prefix):
    mode = input[prefix+"_period_mode"]()
    if mode=="day":
        day = input[prefix+"_day"]() or LAST_DAY
        return pd.Timestamp(day),pd.Timestamp(day),True
    interval = input[prefix+"_range"]()
    if not interval or not all(interval):
        return DB.first,DB.last,False
    first,last = map(pd.Timestamp,interval)
    return first,min(last,DB.last),False


def set_period(prefix, period):
    first,last,single = period
    ui.update_radio_buttons(prefix+"_period_mode",selected="day" if single else "range")
    ui.update_date(prefix+"_day",value=last.date())
    ui.update_date_range(prefix+"_range",start=first.date(),end=last.date())


def count_label(n, total):
    return f"{number(n)} из {number(total)}" if total else "Нет наблюдений"


def nps_value(row):
    return (row["promoters"]-row["critics"])*100/row["nps_n"] if row["nps_n"] else None


def csi_value(row):
    return 10*row["csi_sum"]/row["csi_n"] if row["csi_n"] else None


def signed(value):
    return "—" if value is None or pd.isna(value) else f"{'+' if value>0 else ''}{number(value)}"


def details_value(value, denominator, suffix=""):
    return T.div(T.strong("—" if value is None or pd.isna(value) else number(value,1)+suffix),
                 T.small(f"n = {number(denominator)}"),class_="stack-value")


def portfolio_card(row,column):
    key,label,caption,den,color = column
    return metric(label,caption,ratio(row[key],row[den]),count_label(row[key],row[den]),color)


def nps_card(row):
    den=row["nps_n"]
    count_categories=[("Критики",row["critics"],COLORS["rust"]),("Нейтралы",row["neutral"],COLORS["blue"]),
                      ("Промоутеры",row["promoters"],COLORS["green"])]
    bands = [T.span(style=f"width:{100*n/den}%;background:{color}",title=f"{label}: {ratio(n,den)}")
             for label,n,color in count_categories] if den else []
    return T.div(T.h3("NPS"),T.div(T.strong(signed(nps_value(row))),T.small(f"{number(den)} ответов"),class_="nps-head"),
                 T.div(*bands,class_="nps-band"),
                 T.div(*(T.div(T.b(ratio(n,den),style=f"color:{color}"),T.small(label)) for label,n,color in count_categories),
                       class_="nps-footer"),class_="metric nps")


def fraction_for(row,key,den="base"):
    return safe_div(row[key],row[den])


def positive_negative_label(row):
    return T.div(T.strong(row["program_name"]),T.small(row["product_line"]),class_="stack-value")


def serve_overview(input,output,open_quality):
    @reactive.calc
    def allowed():
        line=input.o_line()
        return tuple(DB.programs.index[DB.programs.product_line_id.eq(line)]) if line else tuple(PROGRAMS)

    @reactive.effect
    @reactive.event(input.o_line,ignore_init=True)
    def program_choices():
        ids=allowed()
        current=input.o_program() or ()
        ui.update_selectize("o_program",choices={pid:PROGRAMS[pid] for pid in ids},selected=[pid for pid in current if pid in ids])

    @reactive.calc
    def selection():
        ids=allowed()
        chosen=tuple(pid for pid in input.o_program() or () if pid in ids)
        return chosen or ids

    @reactive.calc
    def portfolio():
        first,end,_=read_period(input,"o")
        return DB.portfolio(selection(),first,end)

    @output
    @render.ui
    def overview_cards():
        total=portfolio().sum(numeric_only=True)
        return T.div(*(portfolio_card(total,col) for col in PORTFOLIO_COLUMNS if col[0]!="voluntary"),
                     nps_card(total),metric("CSI","Удовлетворенность",
                                            (number(csi_value(total),1)+"%") if total.csi_n else "—",
                                            f"{number(total.csi_n)} ответов"),class_="metrics overview-metrics")

    @reactive.calc
    def comparison():
        rows=[]
        for pid,source in portfolio().iterrows():
            row={"id":pid,**source.to_dict()}
            for key,_,_,den,_ in PORTFOLIO_COLUMNS:
                row[key+"_sort"]=fraction_for(row,key,den)
            row["nps_sort"]=nps_value(row)
            row["csi_sort"]=csi_value(row)
            rows.append(row)
        return rows

    columns=[Column("Программа","program_name",positive_negative_label)]
    columns.extend(Column(label,key+"_sort",lambda row,k=key,d=den:cell_count(row[k],row[d]),True)
                   for key,label,_,den,_ in PORTFOLIO_COLUMNS)
    columns.extend([
        Column("NPS, пункты","nps_sort",lambda r:T.div(T.strong(signed(r["nps_sort"])),T.small(f"n = {number(r['nps_n'])}"),class_="stack-value"),True),
        Column("CSI","csi_sort",lambda r:details_value(r["csi_sort"],r["csi_n"],"%"),True),
    ])

    def open_program(pid):
        open_quality(pid,read_period(input,"o"))

    current=configure_table(input,output,"overview_table",comparison,columns,
                            scope=lambda:(selection(),read_period(input,"o")),on_select=open_program)

    @output
    @render.ui
    def overview_chart():
        visible,_,total=current()
        if not visible or all(not row["base"] for row in visible):
            return blank("Нет зрелых зачислений за выбранный период.")
        items=[("Доходимость",COLORS["green"]),("Общий отток",COLORS["rose"])]
        bars=[hbar_row(control("overview_chart_event","open",row["id"],row["program_name"],class_="text-button"),
                       [(items[0][0],row["completed"],items[0][1],"white"),(items[1][0],row["churn"],items[1][1],"#863a22")],
                       row["base"]) for row in visible]
        return T.div(legend(items),*bars,axes(100),
                     text_note("База — зачисления из зрелых когорт."),
                     text_note("Показаны программы с текущей страницы сравнения.") if total>10 else None)

    @reactive.effect
    @reactive.event(input.overview_chart_event)
    def chart_selection():
        open_program(input.overview_chart_event()["value"])


def module_choices(pid=None, line=None):
    rows=DB.modules
    if pid:
        rows=rows.loc[rows.program_id.eq(pid)]
        return {OPEN:"Все модули",**rows.module_name.to_dict()}
    if line:
        rows=rows.loc[rows.program_id.isin(DB.programs.index[DB.programs.product_line_id.eq(line)])]
    choices={mid:f"{PROGRAMS[row.program_id]} · {row.module_name}" for mid,row in rows.iterrows()}
    return {OPEN:"Все модули",**choices}


def learners_for(pid):
    e=DB.enrollments.loc[DB.enrollments.program_id.eq(pid)].sort_values(["learner_id","access_on"])
    return {eid:f"{row.learner_id} · {eid} · {fmt_day(row.access_on)}" for eid,row in e.iterrows()}


def update_quality_inputs(pid, mid="", eid=""):
    modules=module_choices(pid)
    people=learners_for(pid)
    ui.update_selectize("q_module",choices=modules,selected=mid if mid in modules else OPEN)
    ui.update_selectize("q_learner",choices={OPEN:"Выберите слушателя",**people},
                        selected=eid if eid in people else OPEN,server=True)


def mark_quality(row,key):
    score=row[key+"_avg"]
    label,color=benchmark(score)
    return T.div(T.strong(fmt_score(score)),T.small(f"{ratio(row[key+'_high'],row[key+'_n'])} оценок 4–5"
                   if row[key+"_n"] else "Нет оценок"),
                 T.small(label,class_=f"benchmark {color}"),class_="stack-value")


def quality_bars(source):
    if not len(source) or not source.forms.sum():
        return blank("За выбранный период нет ответов на анкеты.")
    colors=[COLORS["green"],COLORS["blue"],"#b78245"]
    groups=[]
    for _,r in source.iterrows():
        bars=[]
        for key,label,color in zip(SCORE_NAMES,QUALITY_LABELS,colors):
            score=r[key+"_avg"]
            height=0 if pd.isna(score) else 100*score/5
            title=f"{label}: {fmt_score(score)}; n = {number(r[key+'_n'])}"
            bars.append(T.div(T.div(fmt_score(score),style=f"bottom:{height:.2f}%"),T.span(style=f"height:{height:.2f}%;background:{color}"),
                              title=title, class_="quality-bar",tabindex="0",**{"aria-label":title}))
        groups.append(T.div(T.div(*bars,class_="quality-bars"),T.strong(r.module_name),
                            T.small(f"{number(r.forms)} анкет"),class_="quality-group"))
    return T.div(legend(list(zip(QUALITY_LABELS,colors))),T.div(
        T.div(*(T.span(str(n)) for n in [5,4,3,2,1,0]),class_="quality-ticks"),
        T.div(*groups,class_="quality-groups",style=f"--groups:{len(groups)}"),class_="quality-chart"))


def serve_quality(input,output,open_deal,quality_route):
    selected_detail = reactive.value(None)
    detail_program = reactive.value(None)
    expanded = reactive.value(frozenset())
    expanded_program = reactive.value(None)
    applied_route = None

    @reactive.calc
    def pid():
        return input.q_program() or DEFAULT_QUALITY

    @reactive.calc
    def dates():
        return read_period(input,"q")

    @reactive.calc
    def filter_mid():
        value = input.q_module()
        return value if value in DB.by_program[pid()] else ""

    @reactive.calc
    def detail_mid():
        if filter_mid():
            return filter_mid()
        if detail_program()==pid() and selected_detail() in DB.by_program[pid()]:
            return selected_detail()
        mids=DB.by_program[pid()]
        return mids[2] if pid()==DEFAULT_QUALITY and len(mids)>2 else mids[0]

    @reactive.effect
    @reactive.event(input.q_program,quality_route,ignore_none=False)
    def refresh_context():
        nonlocal applied_route
        current=pid()
        route=quality_route()
        if route is not None and route is not applied_route:
            if route["program"]!=current:
                return
            update_quality_inputs(current,route["module"],route["enrollment"])
            applied_route=route
            return
        update_quality_inputs(current,input.q_module() or "",input.q_learner() or "")

    @reactive.effect
    @reactive.event(input.module_chart_event)
    def select_module():
        mid=input.module_chart_event()["value"]
        if mid in DB.by_program[pid()]:
            selected_detail.set(mid)
            detail_program.set(pid())
            if filter_mid():
                ui.update_selectize("q_module",selected=mid)

    @reactive.effect
    @reactive.event(input.go_quality)
    def quality_for_module():
        expanded.set(frozenset({detail_mid()}))
        expanded_program.set(pid())
        ui.update_navset("quality_mode",selected="ratings")

    @output
    @render.ui
    def dropoff_cards():
        first,end,_=dates()
        row=DB.portfolio([pid()],first,end).iloc[0]
        return T.div(T.div(T.strong(PROGRAMS[pid()]),T.span(BASIS),class_="cohort-line"),
                     T.div(*(portfolio_card(row,col) for col in PORTFOLIO_COLUMNS if col[0]!="completed"),
                           class_="metrics drop-metrics"))

    @reactive.calc
    def drop_modules():
        first,end,_=dates()
        return DB.dropoff(pid(),first,end,"module")

    @reactive.calc
    def drop_disciplines():
        first,end,_=dates()
        source=DB.dropoff(pid(),first,end,"discipline")
        return source.loc[source.module_id.eq(detail_mid())]

    def scale_for(frame,keys):
        ratios=[100*r[k]/r.base for _,r in frame.iterrows() if r.base for k in keys]
        largest=max(ratios,default=0)
        return min(100,max(20,20*int((largest+19.999)//20)))

    @output
    @render.ui
    def module_chart():
        table=drop_modules()
        if filter_mid():
            table=table.loc[[filter_mid()]]
        limit=scale_for(table,("inactive","refund"))
        return T.div(legend([("Неактивность 14+",COLORS["rust"]),("Возвраты",COLORS["blue"])]),
                     *(detail_bar(r.module_name,r.base,r.inactive,r.refund,
                                  action=("module_chart_event","select",mid),active=mid==detail_mid(),limit=limit)
                       for mid,r in table.iterrows()),axes(limit))

    @output
    @render.ui
    def discipline_context():
        return T.p(f"{PROGRAMS[pid()]} / {MODULES[detail_mid()]}",class_="panel-context")

    @reactive.calc
    def discipline_rows():
        return [{"id":key,"name":r.discipline_name,**r.to_dict(),
                 "inactive_pct":safe_div(r.inactive,r.base),"refund_pct":safe_div(r.refund,r.base)}
                for key,r in drop_disciplines().iterrows()]

    discipline_page=configure_table(input,output,"discipline_table",discipline_rows,[
        Column("Дисциплина","name"),Column("Начали","base",lambda r:number(r["base"]),True),
        Column("Неактивность 14+","inactive_pct",lambda r:cell_count(r["inactive"],r["base"]),True),
        Column("Возвраты","refund_pct",lambda r:cell_count(r["refund"],r["base"]),True),
    ],scope=lambda:(pid(),detail_mid(),dates()))

    @output
    @render.ui
    def discipline_chart():
        visible,_,_=discipline_page()
        if not visible:
            return None
        limit=scale_for(drop_disciplines(),("inactive",))
        return T.div(T.h4("Неактивность 14+ по дисциплинам"),
                     *(detail_bar(r["name"],r["base"],r["inactive"],limit=limit) for r in visible),
                     axes(limit),class_="chart-subsection")

    @reactive.calc
    def pace_rows():
        first,end,_=dates()
        rows=DB.pace(pid(),first,end)
        mid=filter_mid()
        if mid:
            rows=[r for r in rows if r["program"] or r["id"]==mid]
        for row in rows:
            for key,*_ in (*PACE_COLUMNS,("inactive",)):
                row[key+"_pct"]=safe_div(row[key],row["base"])
        return rows

    pace_cols=[Column("Программа / модуль","name",lambda r:T.div(T.strong(r["name"]),T.small(f"База: {number(r['base'])}"),class_="stack-value")),
               Column("Срок, дн.","norm",lambda r:number(r["norm"]),True)]
    for key,label in (("earlier","Раньше"),("on_time","В срок"),("later","Позже"),("exited","Выбыли"),
                      ("hanging","Зависшие"),("inactive","Неакт. 14+")):
        pace_cols.append(Column(label,key+"_pct",lambda r,k=key:cell_count(r[k],r["base"]),True))
    pace_cols.append(Column("Медиана, дн.","median",lambda r:number(r["median"],1).removesuffix(",0"),True))
    pace_page=configure_table(input,output,"pace_table",pace_rows,pace_cols,scope=lambda:(pid(),filter_mid(),dates()))

    @output
    @render.ui
    def pace_chart():
        visible,_,_=pace_page()
        if all(not r["base"] for r in visible):
            return blank("Нет зрелых зачислений для программы или модулей за этот период.")
        return T.div(legend([(label,color) for _,label,color,_ in PACE_COLUMNS]),
                     *(hbar_row(r["name"],[(label,r[key],color,ink) for key,label,color,ink in PACE_COLUMNS],r["base"])
                       for r in visible),axes(100))

    @reactive.calc
    def individual():
        eid=input.q_learner()
        if not eid or eid not in DB.enrollments.index or DB.enrollments.loc[eid,"program_id"]!=pid():
            return None
        return DB.path(eid,dates()[1])

    @output
    @render.ui
    def path_chart():
        detail=individual()
        if detail is None:
            return blank("Выберите слушателя, зачисленного к концу периода.")
        e,_,series,total,verdict=detail
        end=dates()[1]
        subtitle=f"{e.learner_id} · {e.enrollment_id} · {PROGRAMS[e.program_id]}"
        pct=0 if not total else 100*len(series)/total
        verdicts=("Раньше срока","В срок","Позже срока","Общий отток","Остальные")
        reasons={
            "refund":"Оформлено выбытие с возвратом.",
            "voluntary":"Оформлено отчисление по собственному без возврата.",
        }
        note=(reasons.get(e.reason) if e.withdrawn else
              ("Программа завершена." if e.finished else
               ("После исходного срока зачисление остается открытым." if e.original_due_on<end else "Исходный срок программы еще не истек.")))
        inactive=f" Неактивность {number(e.inactive_days)} дн. — отдельный сигнал." if e.inactive else ""
        return T.div(T.p(subtitle,class_="panel-context"),
                     T.div(T.strong(ratio(len(series),total)),T.span(f"{number(len(series))} из {number(total)} обязательных дисциплин"),class_="progress-head"),
                     T.div(T.span(style=f"width:{pct}%"),class_="progress-track"),
                     T.h4("Динамика прохождения с даты старта"),progress_chart(e.access_on,end,series,total),
                     T.div(T.h4("Вердикт по программе"),T.div(*(chip(v,"active" if v==verdict else "neutral") for v in verdicts),
                           class_="chip-row"),text_note((note or "")+inactive),class_="verdict"))

    @reactive.calc
    def individual_rows():
        detail=individual()
        if detail is None:
            return []
        e,stages,_,_,_=detail
        chosen=filter_mid()
        rows=[]
        for key,row in stages.iterrows():
            if chosen and key not in {"program",chosen}:
                continue
            passed=row.days
            if pd.isna(passed):
                result,style="Еще не начат",""
            else:
                delta=int(passed)-int(row.planned_days)
                if row.finished:
                    result="Завершен в срок" if delta==0 else f"На {abs(delta)} дн. {'раньше' if delta<0 else 'позже'}"
                    style=""
                elif e.withdrawn:
                    result,style="Выбыл",""
                elif delta>0:
                    result,style=f"Просрочено на {delta} дн.","overdue"
                elif delta<0:
                    result,style=f"Осталось {-delta} дн.",""
                else:
                    result,style="Срок сегодня",""
            rows.append({"id":key,"name":row.module_name,"norm":int(row.planned_days),
                         "days":None if pd.isna(passed) else int(passed),"result":result,"row_class":style})
        return rows

    configure_table(input,output,"listener_table",individual_rows,[
        Column("Программа / модуль","name"),Column("По плану, дн.","norm",lambda r:number(r["norm"]),True),
        Column("Прошло, дн.","days",lambda r:number(r["days"]),True),Column("Результат","result",right=True),
    ],scope=lambda:(pid(),filter_mid(),input.q_learner(),dates()))

    @output
    @render.ui
    def path_deal():
        detail=individual()
        if detail is None:
            return None
        e,*_=detail
        return T.div(text_note(f"Последняя учебная активность: {fmt_day(e.last_activity)}"),
                     ui.input_action_button("go_deal","Сделки с сигналами ›",class_="outline-button"),class_="section-actions")

    @reactive.effect
    @reactive.event(input.go_deal)
    def jump_deal():
        detail=individual()
        if detail is not None:
            e,*_=detail
            open_deal(e.deal_id,e.program_id,e.learner_id,dates())

    @reactive.calc
    def quality_source():
        first,end,_=dates()
        return DB.quality(pid(),first,end,"module"),DB.quality(pid(),first,end,"discipline")

    def expanded_for_program():
        if expanded_program()==pid():
            return expanded()
        return frozenset({detail_mid()})

    @reactive.calc
    def quality_rows():
        module_rows,discipline_rows_=quality_source()
        mid=filter_mid()
        active=expanded_for_program()
        result=[]
        for key,module in module_rows.iterrows():
            if mid and key!=mid:
                continue
            result.append({"id":key,"name":module.module_name,"expanded":key in active,**module.to_dict()})
            if key in active:
                for uid,lesson in discipline_rows_.loc[discipline_rows_.module_id.eq(key)].iterrows():
                    result.append({"id":uid,"name":lesson.discipline_name,"row_class":"nested-row",
                                   "parent":key,"selectable":False,**lesson.to_dict()})
        return result

    def toggle_quality(key):
        if key not in DB.by_program[pid()]:
            return
        expanded.set(expanded_for_program() ^ {key})
        expanded_program.set(pid())

    def quality_name(r):
        if "expanded" in r:
            return T.span("▾ " if r["expanded"] else "▸ ",r["name"])
        return T.span(r["name"],class_="discipline-name")

    cols=[Column("Модуль / дисциплина","name",quality_name)]
    cols.extend(Column(label,key+"_avg",lambda r,k=key:mark_quality(r,k),True)
                for key,label in zip(SCORE_NAMES,QUALITY_LABELS))
    cols.append(Column("Ответы","forms",lambda r:number(r["forms"]),True))
    configure_table(input,output,"quality_table",quality_rows,cols,scope=lambda:(pid(),filter_mid(),dates()),
                    on_select=toggle_quality)

    @output
    @render.ui
    def quality_chart():
        rows,_=quality_source()
        if filter_mid():
            rows=rows.loc[[filter_mid()]]
        return quality_bars(rows)


def deal_candidates(line, pid, learner=None):
    subset=DB.deals
    if line:
        subset=subset.loc[subset.program_id.isin(DB.programs.index[DB.programs.product_line_id.eq(line)])]
    if pid:
        subset=subset.loc[subset.program_id.eq(pid)]
    if learner:
        subset=subset.loc[subset.learner_id.eq(learner)]
    return subset


def update_deal_inputs(line, pid, mid="", learner="", did=""):
    modules=module_choices(pid,line)
    subset=deal_candidates(line,pid)
    learners={lid:lid for lid in sorted(subset.learner_id.unique())}
    ui.update_selectize("d_module",choices=modules,selected=mid if mid in modules else OPEN)
    ui.update_selectize("d_learner",choices={OPEN:"Все слушатели",**learners},
                        selected=learner if learner in learners else OPEN,server=True)
    update_deal_ids(line,pid,learner if learner in learners else OPEN,did)


def update_deal_ids(line,pid,learner,did):
    allowed=deal_candidates(line,pid,learner)
    labels={key:f"{key} · {row.learner_id}" for key,row in allowed.iterrows()}
    ui.update_selectize("d_deal",choices={OPEN:"Все сделки",**labels},selected=did if did in labels else OPEN,server=True)


def serve_deals(input,output,open_quality,deal_route):
    active_selection=reactive.value(None)
    applied_route=None
    previous_scope=None
    previous_learner=None

    @reactive.effect
    @reactive.event(input.d_line,input.d_program,input.d_learner,deal_route,ignore_none=False)
    def refresh_registry_inputs():
        nonlocal applied_route,previous_scope,previous_learner
        line=input.d_line() or OPEN
        pid=input.d_program() or OPEN
        learner=input.d_learner() or OPEN
        route=deal_route()
        if route is not None and route is not applied_route:
            if (line,pid)!=(route["line"],route["program"]):
                return
            update_deal_inputs(line,pid,learner=route["learner"],did=route["deal"])
            applied_route=route
            previous_scope=(line,pid)
            previous_learner=route["learner"]
            return
        if previous_scope is None or line!=previous_scope[0]:
            scope=DB.programs.loc[DB.programs.product_line_id.eq(line)] if line else DB.programs
            choices={OPEN:"Все программы",**scope.program_name.to_dict()}
            pid=pid if pid in choices else OPEN
            ui.update_selectize("d_program",choices=choices,selected=pid)
        if (line,pid)!=previous_scope:
            update_deal_inputs(line,pid,input.d_module() or OPEN,learner,input.d_deal() or OPEN)
        elif learner!=previous_learner:
            update_deal_ids(line,pid,learner,input.d_deal() or OPEN)
        previous_scope=(line,pid)
        previous_learner=learner

    @reactive.calc
    def registry_scope():
        return (read_period(input,"d"),input.d_line(),input.d_program(),input.d_module(),input.d_learner(),
                input.d_deal(), tuple(input.d_status() or ()))

    @reactive.calc
    def filtered_signals():
        (first,end,single),line,pid,mid,learner,did,status=registry_scope()
        signal=DB.signals(end)
        if line:
            signal=signal.loc[signal.program_id.map(DB.programs.product_line_id).eq(line)]
        for key,value in [("program_id",pid),("module",mid),("learner_id",learner),("deal_id",did)]:
            if value:
                signal=signal.loc[signal[key].eq(value)]
        if status:
            valid=signal.loc[signal.signal_id.isin([int(x) for x in status]),"deal_id"]
            signal=signal.loc[signal.deal_id.isin(valid)]
        return signal

    @reactive.calc
    def registry_rows():
        items=[]
        for did,subset in filtered_signals().groupby("deal_id",sort=True):
            first=subset.iloc[0]
            ids=sorted(int(sid) for sid in subset.signal_id)
            dates=tuple((int(r.signal_id),r.since,int(r.days)) for r in subset.itertuples(index=False))
            stages=[DB.rules[sid]["этап"] for sid in ids]
            first_rule=DB.rules[ids[-1]]
            items.append({"id":did,"learner":first.learner_id,"program_id":first.program_id,
                          "program":PROGRAMS[first.program_id],"stage":stages[-1],"module":first.module,
                          "status":len(ids),"signal_ids":ids,"dates":dates,"enrollment":first.enrollment_id,
                          "owner":first_rule["ответственные"],"action":first_rule["следующее_действие"]})
        return items

    @reactive.calc
    def selected_deal():
        available={r["id"]:r for r in registry_rows()}
        route=deal_route()
        for did in (input.d_deal(),active_selection(),route["deal"] if route else None):
            if did in available:
                return available[did]
        return next(iter(available.values()),None)

    def select_deal(did):
        active_selection.set(did)

    def deal_name(r):
        return T.div(T.strong(r["id"]),T.small(r["learner"]),class_="stack-value")

    def program_and_stage(r):
        return T.div(T.strong(r["program"]),T.small(r["stage"]),
                     T.small(MODULES.get(r["module"],"")),class_="stack-value")

    def status_cell(r):
        return T.div(*(T.div(chip(DB.rules[sid]["сигнал"],"risk"),
                           T.small(f"{fmt_day(since)} · {number(days)} дн."),class_="stack-value")
                       for sid,since,days in r["dates"]),class_="status-list")

    def owner_cell(r):
        return T.div(T.strong(r["owner"]),T.small(r["action"]),class_="stack-value")

    configure_table(input,output,"deals_table",registry_rows,[
        Column("Сделка","id",deal_name),
        Column("Программа и этап","program",program_and_stage),
        Column("Статус","status",status_cell),
        Column("Ответственный и действие","owner",owner_cell),
    ],scope=registry_scope,on_select=select_deal,
      selected=lambda:selected_deal()["id"] if selected_deal() else None)

    @output
    @render.ui
    def registry_count():
        signals=filtered_signals()
        return T.div(chip(f"Сделок: {number(signals.deal_id.nunique())}","active"),
                     chip(f"Активных статусов: {number(len(signals))}"),class_="registry-count")

    @output
    @render.ui
    def signal_thresholds():
        counts=filtered_signals().groupby("signal_id").deal_id.nunique()
        rows=[]
        for sid,rule in DB.rules.items():
            rows.append(T.tr(T.td(rule["сигнал"]),T.td(rule["короткая_подпись_условия"]),
                             T.td(number(counts.get(sid,0)),class_="num")))
        return T.div(T.div(T.table(T.thead(T.tr(T.th("Статус",scope="col"),T.th("Когда срабатывает",scope="col"),
                  T.th("Сделок",scope="col",class_="num"))),T.tbody(*rows),class_="data-table table-tight"),class_="table-scroll"),
                     text_note("Сделка учитывается по каждому активному статусу."))

    @output
    @render.ui
    def deal_detail():
        selected=selected_deal()
        if not selected:
            return blank("На эту дату по выбранным фильтрам активных сигналов нет.")
        blocks=[]
        for sid,since,days in selected["dates"]:
            rule=DB.rules[sid]
            compare="≥" if rule["сравнение"]=="gte" else ">"
            blocks.append(T.section(T.h4(rule["сигнал"]),
                                    T.p(f"{fmt_day(since)} · {number(days)} дн. (порог {compare} {rule['порог_дней']})"),
                                    T.p(rule["основание_отсчета"],class_="note"),
                                    T.p(rule["следующее_действие"]),class_="signal-detail"))
        return T.div(T.strong(f"{selected['id']} · {selected['learner']}"),
                     T.p(selected["program"],class_="panel-context"),*blocks,
                     ui.input_action_button("go_path","Учебный путь ›",class_="outline-button")
                     if isinstance(selected["enrollment"],str) else text_note("Учебный путь появится после выдачи доступа."))

    @reactive.effect
    @reactive.event(input.go_path)
    def jump_path():
        row=selected_deal()
        if row and isinstance(row["enrollment"],str):
            open_quality(row["program_id"],read_period(input,"d"),row["module"] or "",row["enrollment"])


def server(input,output,session):
    quality_route=reactive.value(None)
    deal_route=reactive.value(None)

    def open_quality(pid,period,mid="",eid=""):
        if pid not in PROGRAMS:
            return
        quality_route.set({"program":pid,"module":mid,"enrollment":eid})
        ui.update_selectize("q_program",selected=pid)
        set_period("q",period)
        ui.update_navset("screen",selected="quality")
        ui.update_navset("quality_mode",selected="pace" if eid else "dropoff")
        if eid:
            ui.update_navset("pace_mode",selected="listener")

    def open_deal(did,pid,lid,period):
        line=DB.programs.loc[pid,"product_line_id"]
        deal_route.set({"deal":did,"learner":lid,"program":pid,"line":line})
        programs=DB.programs.loc[DB.programs.product_line_id.eq(line)].program_name.to_dict()
        ui.update_selectize("d_line",selected=line)
        ui.update_selectize("d_program",choices={OPEN:"Все программы",**programs},selected=pid)
        ui.update_selectize("d_status",selected=[])
        set_period("d",period)
        ui.update_navset("screen",selected="deals")

    serve_overview(input,output,open_quality)
    serve_quality(input,output,open_deal,quality_route)
    serve_deals(input,output,open_quality,deal_route)

    @output
    @render.ui
    def role_label():
        active=input.screen()
        if active=="deals" or (active=="quality" and input.quality_mode()=="pace" and input.pace_mode()=="listener"):
            return T.span("Руководитель сопровождения",class_="role-tag")
        return T.span("Лид-методолог" if active=="quality" else "Директор по продукту",class_="role-tag")


app=App(app_ui,server,static_assets=ROOT/"www")
