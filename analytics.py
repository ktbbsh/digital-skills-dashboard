"""Calculations on dated source records, independent of the Shiny session."""

import json
from functools import lru_cache
from pathlib import Path
from zipfile import ZipFile

import pandas as pd

DAY = pd.Timedelta(days=1)
D14 = 14 * DAY
D30 = 30 * DAY
ID_TYPES = {"program_id": str, "stage_id": str}
DATE_NAMES = {
    "paid_on", "contract_active_from", "contract_ended_on", "access_on", "first_login_on",
    "original_due_on", "current_due_on", "completed_on", "withdrawn_on", "document_issued_on",
    "refunded_on", "started_on", "planned_resume_on", "resumed_on", "approved_on",
    "prior_due_on", "new_due_on", "event_on", "answered_on",
}
SCORE_NAMES = ("satisfaction_score", "materials_quality_score", "perceived_usefulness_score")


def read_table(archive, name):
    with archive.open(name + ".csv") as stream:
        table = pd.read_csv(stream, dtype=ID_TYPES, encoding="utf-8-sig")
    for column in table.columns.intersection(DATE_NAMES):
        table[column] = pd.to_datetime(table[column], format="%Y-%m-%d")
    return table


def date_mask(series, first, last):
    return series.between(first, last, inclusive="both")


def grouped_count(frame):
    return frame.groupby("program_id").size()


def safe_div(num, den):
    return num / den if den else None


def maturity_counts(state):
    return {
        "base": len(state),
        "completed": int(state.finished.sum()),
        "refund": int((state.reason == "refund").sum()),
        "voluntary": int((state.reason == "voluntary").sum()),
        "hanging": int(state.open.sum()),
    }


class School:
    def __init__(self, data_path):
        with ZipFile(Path(data_path) / "school_data.zip") as bundle:
            self.programs = read_table(bundle, "programs").set_index("program_id")
            self.modules = read_table(bundle, "modules").set_index("module_id")
            self.disciplines = read_table(bundle, "disciplines").set_index("discipline_id")
            self.learners = read_table(bundle, "learners").set_index("learner_id")
            self.deals = read_table(bundle, "deals").set_index("deal_id", drop=False)
            self.enrollments = read_table(bundle, "enrollments").set_index("enrollment_id", drop=False)
            self.refunds = read_table(bundle, "refunds")
            self.pauses = read_table(bundle, "pauses")
            self.extensions = read_table(bundle, "extensions")
            self.events = read_table(bundle, "learning_events")
            self.final_surveys = read_table(bundle, "final_surveys")
            self.discipline_surveys = read_table(bundle, "discipline_surveys")
            self.module_progress = read_table(bundle, "module_progress")
            self.discipline_progress = read_table(bundle, "discipline_progress")
            with bundle.open("program_metrics_asof.csv") as stream:
                bounds = pd.read_csv(stream, usecols=["period_from", "period_to"]).iloc[0]
        self.first = pd.Timestamp(bounds.period_from)
        self.last = pd.Timestamp(bounds.period_to)
        self.module_progress = self.module_progress.join(
            self.modules[["module_order", "onboarding", "planned_days"]], on="module_id"
        )
        self.discipline_progress = self.discipline_progress.join(
            self.disciplines[["discipline_order", "required"]], on="discipline_id"
        )
        self.events = self.events.sort_values("event_on", kind="stable")
        self.module_progress = self.module_progress.sort_values(["module_order", "started_on"], kind="stable")
        self.discipline_progress = self.discipline_progress.sort_values(["discipline_order", "started_on"], kind="stable")
        self.extensions = self.extensions.sort_values(["approved_on", "extension_id"], kind="stable")
        self.by_program = {pid: tuple(rows.index) for pid, rows in self.modules.groupby("program_id", sort=False)}
        with (Path(data_path) / "signal_rules.json").open(encoding="utf-8") as source:
            self.rules = {row["id"]: row for row in json.load(source)["сигналы"]}

    @lru_cache(maxsize=5)
    def state(self, end):
        """Rebuild state on the last day of the period, using events known by then."""
        e = self.enrollments.loc[self.enrollments.access_on.le(end)].copy()
        e["finished"] = e.completed_on.le(end)
        e["withdrawn"] = e.withdrawn_on.le(end)
        e["open"] = ~(e.finished | e.withdrawn)
        e["reason"] = e.withdrawal_reason.where(e.withdrawn)
        e["first_login_on"] = e.first_login_on.where(e.first_login_on.le(end))
        extensions = self.extensions.loc[self.extensions.approved_on.le(end)]
        amended_due = extensions.drop_duplicates("enrollment_id", keep="last").set_index("enrollment_id").new_due_on
        e["due"] = amended_due.reindex(e.index).fillna(e.original_due_on)
        pauses = self.pauses.loc[self.pauses.started_on.le(end)]
        resumed = pauses.loc[pauses.resumed_on.le(end)].groupby("enrollment_id").resumed_on.max()
        paused = pauses.loc[~pauses.resumed_on.le(end), "enrollment_id"]
        e["paused"] = e.index.isin(paused)
        activity = self.events.loc[self.events.event_on.le(end)].groupby("enrollment_id").event_on.max()
        e["last_activity"] = activity.reindex(e.index)
        anchor = pd.concat([e.first_login_on, e.last_activity, resumed.reindex(e.index)], axis=1).max(axis=1)
        e["inactive_from"] = anchor
        e["inactive_days"] = (end - anchor).dt.days
        e["inactive"] = e.open & ~e.paused & e.inactive_days.ge(14)
        open_modules = self.module_progress.loc[
            self.module_progress.started_on.le(end) & ~self.module_progress.completed_on.le(end)
        ]
        open_stage = open_modules.drop_duplicates("enrollment_id", keep="last").set_index("enrollment_id")
        e["module"] = open_stage.module_id.reindex(e.index).where(e.open)
        e["module_start"] = open_stage.started_on.reindex(e.index).where(e.open)
        e["module_norm"] = open_stage.planned_days.reindex(e.index).where(e.open)
        intro_done = self.module_progress.loc[
            self.module_progress.onboarding.eq(1) & self.module_progress.completed_on.le(end), "enrollment_id"
        ]
        e["intro_done"] = e.index.isin(intro_done)
        return e

    def portfolio(self, program_ids, first, end):
        ids = list(program_ids)
        state = self.state(end)
        state = state.loc[state.program_id.isin(ids)]
        mature = state.loc[date_mask(state.original_due_on + DAY, first, end)]
        early = state.loc[date_mask(state.access_on + D30, first, end)]
        early_exits = early.loc[early.withdrawn & early.withdrawn_on.le(early.access_on + D30)]
        surveys = self.final_surveys.loc[
            self.final_surveys.program_id.isin(ids) & date_mask(self.final_surveys.answered_on, first, end)
        ]
        out = self.programs.loc[ids, ["program_name", "product_line"]].copy()
        nps = surveys.nps_score
        counts = {
            "base": grouped_count(mature),
            "completed": grouped_count(mature.loc[mature.finished]),
            "refund": grouped_count(mature.loc[mature.reason.eq("refund")]),
            "voluntary": grouped_count(mature.loc[mature.reason.eq("voluntary")]),
            "hanging": grouped_count(mature.loc[mature.open]),
            "early_base": grouped_count(early),
            "early_exits": grouped_count(early_exits),
            "critics": grouped_count(surveys.loc[nps.le(6)]),
            "neutral": grouped_count(surveys.loc[nps.between(7, 8)]),
            "promoters": grouped_count(surveys.loc[nps.ge(9)]),
            "csi_n": grouped_count(surveys.loc[surveys.csi_score.notna()]),
            "csi_sum": surveys.groupby("program_id").csi_score.sum(),
        }
        for name, series in counts.items():
            out[name] = series.reindex(out.index, fill_value=0).astype(int)
        out["churn"] = out[["refund", "voluntary", "hanging"]].sum(axis=1)
        out["nps_n"] = out[["critics", "neutral", "promoters"]].sum(axis=1)
        return out

    def dropoff(self, pid, first, end, level):
        if level == "module":
            key, catalog, progress = "module_id", self.modules, self.module_progress
        else:
            key, catalog, progress = "discipline_id", self.disciplines, self.discipline_progress
        result = catalog.loc[catalog.program_id.eq(pid)].copy()
        eligible = progress.loc[progress.program_id.eq(pid) & date_mask(progress.started_on + D14, first, end)]
        state = self.state(end)
        inactive_ids = state.index[state.inactive]
        inactive = eligible.loc[eligible.enrollment_id.isin(inactive_ids) & ~eligible.completed_on.le(end)]
        refund_pairs = self.refunds.loc[
            self.refunds.program_id.eq(pid) & self.refunds.refunded_on.le(end) & self.refunds[key].notna(),
            ["enrollment_id", key],
        ].drop_duplicates()
        attributed = eligible.merge(refund_pairs, on=["enrollment_id", key])
        result["base"] = eligible.groupby(key).size().reindex(result.index, fill_value=0)
        result["inactive"] = inactive.groupby(key).size().reindex(result.index, fill_value=0)
        result["refund"] = attributed.groupby(key).size().reindex(result.index, fill_value=0)
        return result

    def net_days(self, periods):
        """Subtract overlaps with approved pause intervals (resume day is a study day)."""
        if periods.empty:
            return pd.Series(index=periods.index, dtype="int64")
        spans = periods[["enrollment_id", "started_on", "end"]].reset_index(drop=True)
        spans["row_number"] = spans.index
        paused = spans.merge(self.pauses[["enrollment_id", "started_on", "resumed_on"]],
                             how="left", on="enrollment_id", suffixes=("", "_pause"))
        left = paused[["started_on", "started_on_pause"]].max(axis=1)
        right = paused[["end", "resumed_on"]].min(axis=1)
        overlap = (right-left).dt.days.clip(lower=0).where(paused.started_on_pause.notna(), 0)
        excluded = overlap.groupby(paused.row_number).sum().reindex(spans.index, fill_value=0)
        days = (spans.end-spans.started_on).dt.days - excluded
        return pd.Series(days.to_numpy(), index=periods.index, dtype="int64")

    def pace_row(self, stages, state, first, end, norm):
        stages = stages.loc[date_mask(stages.started_on + (int(norm)+1)*DAY, first, end)].copy()
        done = stages.loc[stages.completed_on.le(end)].copy()
        done["end"] = done.completed_on
        elapsed = self.net_days(done)
        unfinished = state.reindex(stages.loc[~stages.completed_on.le(end), "enrollment_id"])
        exits = unfinished.reason.isin(["refund","voluntary"])
        hanging = unfinished.open.fillna(False)
        return {
            "base": len(stages), "norm": int(norm),
            "earlier": int(elapsed.lt(norm).sum()), "on_time": int(elapsed.eq(norm).sum()),
            "later": int(elapsed.gt(norm).sum()), "exited": int(exits.sum()),
            "hanging": int(hanging.sum()), "inactive": int((hanging & unfinished.inactive.fillna(False)).sum()),
            "median": None if elapsed.empty else float(elapsed.median()),
        }

    def pace(self, pid, first, end):
        state = self.state(end)
        program = self.programs.loc[pid]
        e = state.loc[state.program_id.eq(pid), ["enrollment_id","access_on","completed_on"]]
        rows = [{
            "id": pid, "name": program.program_name, "program": True,
            **self.pace_row(e.rename(columns={"access_on":"started_on"}), state, first, end, program.planned_days),
        }]
        modules = self.module_progress.loc[self.module_progress.program_id.eq(pid)]
        for mid in self.by_program[pid]:
            record = self.modules.loc[mid]
            rows.append({"id":mid, "name":record.module_name, "program":False,
                         **self.pace_row(modules.loc[modules.module_id.eq(mid)], state, first, end, record.planned_days)})
        return rows

    def quality(self, pid, first, end, level):
        key, catalog = ("module_id",self.modules) if level=="module" else ("discipline_id",self.disciplines)
        responses = self.discipline_surveys.loc[
            self.discipline_surveys.program_id.eq(pid) & date_mask(self.discipline_surveys.answered_on, first, end)
        ]
        rows = catalog.loc[catalog.program_id.eq(pid)].copy()
        group = responses.groupby(key)
        rows["forms"] = group.size().reindex(rows.index, fill_value=0)
        for score in SCORE_NAMES:
            rows[score+"_avg"] = group[score].mean().reindex(rows.index)
            rows[score+"_n"] = group[score].count().reindex(rows.index, fill_value=0)
            rows[score+"_high"] = responses.loc[responses[score].ge(4)].groupby(key).size().reindex(rows.index, fill_value=0)
        return rows

    def path(self, eid, end):
        state = self.state(end)
        if eid not in state.index:
            return None
        e = state.loc[eid]
        program = self.programs.loc[e.program_id]
        cutoff = min(end, e.withdrawn_on) if e.withdrawn else end
        modules = self.modules.loc[self.by_program[e.program_id], ["module_name","planned_days"]].copy()
        progress = self.module_progress.loc[self.module_progress.enrollment_id.eq(eid)]
        modules = modules.join(progress.set_index("module_id")[["started_on","completed_on"]])
        head = pd.DataFrame([{"module_name":program.program_name,"planned_days":program.planned_days,
                              "started_on":e.access_on,"completed_on":e.completed_on}], index=["program"])
        stages = pd.concat([head,modules])
        started = stages.started_on.le(end)
        done = stages.completed_on.le(end)
        stages["enrollment_id"] = eid
        stages["end"] = stages.completed_on.where(done, cutoff)
        stages["days"] = self.net_days(stages.loc[started]).reindex(stages.index)
        stages["finished"] = done
        lessons = self.discipline_progress.loc[
            self.discipline_progress.enrollment_id.eq(eid) & self.discipline_progress.required.eq(1)
            & self.discipline_progress.completed_on.le(end), "completed_on"
        ]
        trajectory = sorted(lessons.tolist())
        if e.finished:
            delta = int(stages.loc["program","days"])-program.planned_days
            verdict = "Раньше срока" if delta<0 else "В срок" if delta==0 else "Позже срока"
        elif e.reason in {"refund","voluntary"} or e.original_due_on < end:
            verdict = "Общий отток"
        else:
            verdict = "Остальные"
        return e, stages, trajectory, int(program.required_discipline_count), verdict

    @lru_cache(maxsize=5)
    def signals(self, end):
        e = self.state(end)
        open_deals = self.deals.loc[
            self.deals.paid_on.le(end) & self.deals.contract_active_from.le(end)
            & ~self.deals.contract_ended_on.le(end) & ~self.deals.access_on.le(end)
        ]
        live = e.loc[e.open & ~e.paused]
        started_modules = live.loc[live.module_start.notna()].copy()
        starting = started_modules.assign(started_on=started_modules.module_start, end=end)
        elapsed = self.net_days(starting)
        late_module = elapsed-started_modules.module_norm
        extension = started_modules.original_due_on.lt(end) & started_modules.due.ge(end) & started_modules.due.gt(started_modules.original_due_on)
        completed = e.loc[e.finished & ~e.document_issued_on.le(end)]
        new_deals = open_deals.assign(enrollment_id=None, module=None)
        candidates = (
            (1,new_deals,new_deals.paid_on,(end-new_deals.paid_on).dt.days),
            (2,live.loc[live.first_login_on.isna()],live.access_on,(end-live.access_on).dt.days),
            (3,live.loc[~live.intro_done],live.first_login_on,(end-live.first_login_on).dt.days),
            (4,live,live.inactive_from,live.inactive_days),
            (5,started_modules.loc[~extension],started_modules.module_start,late_module),
            (6,live,live.due,(end-live.due).dt.days),
            (7,completed,completed.completed_on,(end-completed.completed_on).dt.days),
        )
        signals = []
        for signal_id, rows, since, days in candidates:
            rule = self.rules[signal_id]
            days = days.reindex(rows.index)
            threshold = rule["порог_дней"]
            meets = days.ge(threshold) if rule["сравнение"]=="gte" else days.gt(threshold)
            rows = rows.loc[meets, ["deal_id","enrollment_id","learner_id","program_id","module"]].copy()
            rows["signal_id"] = signal_id
            rows["days"] = days.loc[rows.index].astype(int)
            rows["since"] = since.reindex(rows.index)
            signals.append(rows)
        return pd.concat(signals, ignore_index=True)
