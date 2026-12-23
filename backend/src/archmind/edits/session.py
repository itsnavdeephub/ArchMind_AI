"""Versioned edit session with full re-validation, rules, cost diffs, hard-rule gating, and undo."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from archmind.cost.estimator import estimate_cost
from archmind.cost.schemas import CostEstimate, TakeoffAssumptions
from archmind.edits.applier import apply_command_to_model
from archmind.edits.parser import EditParser, RuleBasedEditParser
from archmind.edits.schemas import (
    ChangeDiff,
    CostDelta,
    EditCommand,
    EditOutcome,
    RuleDelta,
    UndoCommand,
)
from archmind.models.building import BuildingModel, ModelVersion
from archmind.rules.engine import evaluate_bylaws
from archmind.rules.schemas import BylawRuleSet, RuleCheckType, RuleEvaluationReport, RuleStatus
from archmind.validation.validator import ValidationResult, validate_building_model


@dataclass
class VersionSnapshot:
    """Immutable stored revision inside EditSession history."""

    version: int
    model: BuildingModel
    validation: ValidationResult
    rule_report: RuleEvaluationReport | None
    cost_estimate: CostEstimate | None
    summary: str


def _is_rule_worse(old_res, new_res) -> bool:
    if old_res.status != RuleStatus.FAIL and new_res.status == RuleStatus.FAIL:
        return True
    if old_res.status == RuleStatus.FAIL and new_res.status == RuleStatus.FAIL:
        if old_res.measured_value is None or new_res.measured_value is None:
            return False
        max_checks = {
            RuleCheckType.GROUND_COVERAGE_MAX,
            RuleCheckType.FAR_MAX,
            RuleCheckType.BUILDING_HEIGHT_MAX,
            RuleCheckType.STAIR_RISER_HEIGHT_MAX,
        }
        if new_res.check in max_checks:
            return float(new_res.measured_value) > float(old_res.measured_value) + 1e-6
        return float(new_res.measured_value) < float(old_res.measured_value) - 1e-6
    return False


def _compute_diff(
    prev: VersionSnapshot,
    curr_validation: ValidationResult,
    curr_rules: RuleEvaluationReport | None,
    curr_cost: CostEstimate | None,
    geometry_changes: list[str],
) -> ChangeDiff:
    rule_changes: list[RuleDelta] = []
    if prev.rule_report and curr_rules:
        old_map = {r.rule_id: r for r in prev.rule_report.results}
        for new_r in curr_rules.results:
            old_r = old_map.get(new_r.rule_id)
            if old_r and (old_r.status != new_r.status or old_r.measured_value != new_r.measured_value):
                rule_changes.append(
                    RuleDelta(
                        rule_id=new_r.rule_id,
                        old_status=old_r.status.value,
                        new_status=new_r.status.value,
                        message=new_r.message,
                    )
                )

    cost_changes: list[CostDelta] = []
    low_d: float | None = None
    exp_d: float | None = None
    high_d: float | None = None
    if prev.cost_estimate and curr_cost:
        old_items = {i.item_key: i for i in prev.cost_estimate.items}
        for new_i in curr_cost.items:
            old_i = old_items.get(new_i.item_key)
            if old_i and (
                abs(new_i.quantity - old_i.quantity) > 1e-6
                or new_i.cost_expected != old_i.cost_expected
            ):
                ed = (
                    round(new_i.cost_expected - old_i.cost_expected, 2)
                    if (new_i.cost_expected is not None and old_i.cost_expected is not None)
                    else None
                )
                cost_changes.append(
                    CostDelta(
                        item_key=new_i.item_key,
                        unit=new_i.unit,
                        old_qty=old_i.quantity,
                        new_qty=new_i.quantity,
                        qty_delta=round(new_i.quantity - old_i.quantity, 4),
                        old_expected=old_i.cost_expected,
                        new_expected=new_i.cost_expected,
                        expected_delta=ed,
                    )
                )
        if prev.cost_estimate.total_low is not None and curr_cost.total_low is not None:
            low_d = round(curr_cost.total_low - prev.cost_estimate.total_low, 2)
        if prev.cost_estimate.total_expected is not None and curr_cost.total_expected is not None:
            exp_d = round(curr_cost.total_expected - prev.cost_estimate.total_expected, 2)
        if prev.cost_estimate.total_high is not None and curr_cost.total_high is not None:
            high_d = round(curr_cost.total_high - prev.cost_estimate.total_high, 2)

    return ChangeDiff(
        geometry_changes=geometry_changes,
        rule_changes=rule_changes,
        cost_changes=cost_changes,
        total_low_delta=low_d,
        total_expected_delta=exp_d,
        total_high_delta=high_d,
    )


class EditSession:
    """Manages iterative edits with hard-rule gating, diff reporting, version history, and undo."""

    def __init__(
        self,
        initial_model: BuildingModel,
        ruleset: BylawRuleSet | None = None,
        rates_csv_path: str | Path | None = None,
        cost_assumptions: TakeoffAssumptions | None = None,
        parser: EditParser | None = None,
    ) -> None:
        self.ruleset = ruleset
        self.rates_csv_path = Path(rates_csv_path) if rates_csv_path is not None else None
        self.cost_assumptions = cost_assumptions
        self.parser = parser or RuleBasedEditParser()

        init_copy = initial_model.model_copy(deep=True)
        init_val = validate_building_model(init_copy)
        init_rules = evaluate_bylaws(init_copy, ruleset) if ruleset is not None else None
        init_cost = (
            estimate_cost(init_copy, self.rates_csv_path, self.cost_assumptions)
            if self.rates_csv_path is not None
            else None
        )
        base_ver = max(v.version for v in init_copy.versions)
        self.history: list[VersionSnapshot] = [
            VersionSnapshot(
                version=base_ver,
                model=init_copy,
                validation=init_val,
                rule_report=init_rules,
                cost_estimate=init_cost,
                summary="Initial baseline version.",
            )
        ]

    @property
    def current(self) -> VersionSnapshot:
        return self.history[-1]

    @property
    def model(self) -> BuildingModel:
        return self.current.model.model_copy(deep=True)

    @property
    def version_numbers(self) -> list[int]:
        return [s.version for s in self.history]

    def apply_text(self, text: str) -> EditOutcome:
        parsed = self.parser.parse(text)
        if parsed.status == "ambiguous":
            return EditOutcome(
                status="ambiguous",
                message=parsed.message,
                clarification_question=parsed.ambiguity.question if parsed.ambiguity else parsed.message,
                candidates=parsed.ambiguity.candidates if parsed.ambiguity else [],
                version=self.current.version,
                validation=self.current.validation,
                rule_report=self.current.rule_report,
                cost_estimate=self.current.cost_estimate,
            )
        if parsed.status == "unsupported" or parsed.command is None:
            return EditOutcome(
                status="unsupported",
                message=parsed.message,
                version=self.current.version,
                validation=self.current.validation,
                rule_report=self.current.rule_report,
                cost_estimate=self.current.cost_estimate,
            )
        return self.apply_command(parsed.command, raw_text=text)

    def undo(self) -> EditOutcome:
        if len(self.history) <= 1:
            return EditOutcome(
                status="rejected",
                command=UndoCommand(),
                message=f"Already at initial version {self.current.version}; nothing to undo.",
                rejection_reasons=["No earlier version in history."],
                version=self.current.version,
                validation=self.current.validation,
                rule_report=self.current.rule_report,
                cost_estimate=self.current.cost_estimate,
            )
        undone_snap = self.history.pop()
        restored = self.current
        diff = _compute_diff(
            undone_snap,
            restored.validation,
            restored.rule_report,
            restored.cost_estimate,
            [f"Undid version {undone_snap.version} ({undone_snap.summary}); restored version {restored.version}."],
        )
        return EditOutcome(
            status="undone",
            command=UndoCommand(),
            message=f"Reverted version {undone_snap.version} back to version {restored.version}.",
            version=restored.version,
            validation=restored.validation,
            rule_report=restored.rule_report,
            cost_estimate=restored.cost_estimate,
            diff=diff,
        )

    def apply_command(self, cmd: EditCommand, raw_text: str | None = None) -> EditOutcome:
        if isinstance(cmd, UndoCommand):
            return self.undo()

        prev = self.current
        applied = apply_command_to_model(prev.model, cmd)

        if applied.status == "ambiguous":
            return EditOutcome(
                status="ambiguous",
                command=cmd,
                message=applied.message,
                clarification_question=applied.message,
                candidates=applied.candidates or [],
                version=prev.version,
                validation=prev.validation,
                rule_report=prev.rule_report,
                cost_estimate=prev.cost_estimate,
            )
        if applied.status == "rejected" or applied.model is None:
            return EditOutcome(
                status="rejected",
                command=cmd,
                message=applied.message,
                rejection_reasons=[applied.message],
                version=prev.version,
                validation=prev.validation,
                rule_report=prev.rule_report,
                cost_estimate=prev.cost_estimate,
            )

        candidate = applied.model
        val_res = validate_building_model(candidate)
        rule_res = evaluate_bylaws(candidate, self.ruleset) if self.ruleset is not None else None

        reasons: list[str] = []
        if not val_res.is_valid:
            for issue in val_res.issues:
                reasons.append(f"[{issue.code}] {issue.message}")

        if rule_res is not None and prev.rule_report is not None:
            old_map = {r.rule_id: r for r in prev.rule_report.results}
            for new_r in rule_res.results:
                old_r = old_map.get(new_r.rule_id)
                if old_r and _is_rule_worse(old_r, new_r):
                    reasons.append(
                        f"[BYLAW:{new_r.rule_id}] {new_r.message} (clause {new_r.clause})"
                    )

        if reasons:
            return EditOutcome(
                status="rejected",
                command=cmd,
                message="Edit rejected because it breaks hard rule(s): " + "; ".join(reasons),
                rejection_reasons=reasons,
                version=prev.version,
                validation=prev.validation,
                rule_report=prev.rule_report,
                cost_estimate=prev.cost_estimate,
            )

        cost_res = (
            estimate_cost(candidate, self.rates_csv_path, self.cost_assumptions)
            if self.rates_csv_path is not None
            else None
        )
        new_ver = prev.version + 1
        summary = applied.message
        candidate.versions.append(
            ModelVersion(
                version=new_ver,
                parent_version=prev.version,
                created_at=datetime.now(timezone.utc),
                author="archmind-edit-engine",
                summary=summary,
                change_commands=[raw_text or cmd.model_dump_json()],
            )
        )
        diff = _compute_diff(prev, val_res, rule_res, cost_res, applied.geometry_changes or [summary])
        snap = VersionSnapshot(
            version=new_ver,
            model=candidate,
            validation=val_res,
            rule_report=rule_res,
            cost_estimate=cost_res,
            summary=summary,
        )
        self.history.append(snap)
        return EditOutcome(
            status="applied",
            command=cmd,
            message=f"Applied v{new_ver}: {summary}",
            version=new_ver,
            validation=val_res,
            rule_report=rule_res,
            cost_estimate=cost_res,
            diff=diff,
        )
