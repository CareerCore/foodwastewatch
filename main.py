"""Command-line interface for FoodWasteWatch operations.

Usage:
    python main.py train [--mode quick|extensive]
    python main.py evaluate
    python main.py report
    python main.py serve [--port 8000] [--host 127.0.0.1]
"""

import argparse
import json
import logging
import sys
from pathlib import Path

# Ensure root workspace directory is in python search path
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from foodwastewatch.config import REPORTS_DIR

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("foodwastewatch")


def cmd_train(args: argparse.Namespace) -> int:
    """Train models, evaluate performance, and generate reports."""
    try:
        from foodwastewatch.train import train_all
    except ImportError:
        print("Base model training is not part of this distribution.")
        return 1

    mode = args.mode.upper() if args.mode else "EXTENSIVE"
    logger.info("Executing model training in %s mode...", mode)
    try:
        train_all(run_mode=mode)
    except FileNotFoundError as err:
        logger.error("Training aborted: %s", err)
        return 1
    logger.info("Training complete.")
    return 0


def cmd_evaluate(args: argparse.Namespace) -> int:
    """Read and display measured model performance metrics from reports/metrics.json."""
    metrics_path = REPORTS_DIR / "metrics.json"
    if not metrics_path.exists():
        logger.error(
            "Metrics report not found at %s. Run 'python main.py train' first.",
            metrics_path,
        )
        return 1

    with open(metrics_path, "r", encoding="utf-8") as f:
        m = json.load(f)

    meta = m["metadata"]
    print("=" * 70)
    print(" FoodWasteWatch — Operational Evaluation Metrics")
    print(f" Client: {meta.get('client', 'Saffron & Cedar Kitchens')}")
    print(f" Mode  : {meta.get('run_mode', 'N/A')} | Evaluation Date: {meta.get('training_timestamp', '')[:10]}")
    print("=" * 70)

    eod = m["end_of_day_classifier"]
    print("\n[1] END-OF-DAY WASTE LEVEL CLASSIFIER")
    print(f"  Holdout Accuracy : {eod['test_metrics']['Accuracy']:.4f} (Baseline: {eod['baseline']['Accuracy']:.4f})")
    print(f"  Holdout Macro F1 : {eod['test_metrics']['Macro_F1']:.4f} (Baseline: {eod['baseline']['Macro_F1']:.4f})")
    print(f"  Time-Ordered Acc : {eod.get('time_ordered_test_accuracy', 'N/A')}")
    print("  Per-Class F1 Scores:")
    for lvl in ["Low", "Medium", "High"]:
        scores = eod["class_metrics"].get(lvl, {})
        print(f"    - {lvl:6s}: Precision={scores.get('precision', 0):.2f}, Recall={scores.get('recall', 0):.2f}, F1={scores.get('f1-score', 0):.2f}")

    pre = m["pre_purchase_risk_classifier"]
    print("\n[2] PRE-PURCHASE WASTE RISK CLASSIFIER (DIRECTIONAL WARNING)")
    print(f"  Holdout Accuracy : {pre['test_metrics']['Accuracy']:.4f} (Baseline: {pre['baseline']['Accuracy']:.4f})")
    print(f"  Holdout Macro F1 : {pre['test_metrics']['Macro_F1']:.4f} (Baseline: {pre['baseline']['Macro_F1']:.4f})")
    for lvl in ["Low", "Medium", "High"]:
        scores = pre["class_metrics"].get(lvl, {})
        print(f"    - {lvl:6s}: Precision={scores.get('precision', 0):.2f}, Recall={scores.get('recall', 0):.2f}, F1={scores.get('f1-score', 0):.2f}")

    waste = m["waste_quantity_regression"]
    print("\n[3] WASTE QUANTITY REGRESSORS (UNITS)")
    print(f"  Baseline (Mean)  : MAE={waste['baseline_mean']['MAE']:.2f}, R2={waste['baseline_mean']['R2']:.3f}")
    print(f"  End-of-Day Model : MAE={waste['after_ops']['MAE']:.2f}, RMSE={waste['after_ops']['RMSE']:.2f}, R2={waste['after_ops']['R2']:.3f}")
    print(f"  Pre-Purchase Mod : MAE={waste['pre_purchase']['MAE']:.2f}, RMSE={waste['pre_purchase']['RMSE']:.2f}, R2={waste['pre_purchase']['R2']:.3f}")

    d = m["demand_forecaster"]
    print("\n[4] DAILY DEMAND FORECASTER")
    print(f"  Baseline 1 (Mean): MAE={d['baseline_overall_mean']['MAE']:.2f}, R2={d['baseline_overall_mean']['R2']:.3f}")
    print(f"  Baseline 2 (Grp) : MAE={d['baseline_group_mean']['MAE']:.2f}, R2={d['baseline_group_mean']['R2']:.3f}")
    print(f"  Forecaster Model : MAE={d['test_metrics']['MAE']:.2f}, RMSE={d['test_metrics']['RMSE']:.2f}, R2={d['test_metrics']['R2']:.3f}")
    print(f"  MAE Improvement  : +{d['mae_improvement_pct']:.1f}% vs overall average")

    plan = m["purchase_planning"]
    print("\n[5] PURCHASE PLANNING & SAFETY BUFFER")
    print(f"  Target Service Level   : {plan['target_service_level'] * 100:.0f}%")
    print(f"  Empirical Safety Buffer: +{plan['safety_buffer_pct']:.1f}%")
    print(f"  Realized Test Coverage : {plan['test_coverage_pct']:.1f}%")
    print(f"  Average Surplus Units  : {plan['average_surplus_units']:.1f} units")
    print("=" * 70)
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    """Synchronize README.md with measured performance metrics."""
    try:
        from foodwastewatch.report import update_readme_report
    except ImportError:
        print("Base model training is not part of this distribution.")
        return 1

    logger.info("Updating README.md results section from reports/metrics.json...")
    update_readme_report()
    logger.info("README.md updated successfully.")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    """Launch FastAPI application server using uvicorn."""
    import uvicorn

    host = getattr(args, "host", "127.0.0.1")
    port = getattr(args, "port", 8000)
    logger.info("Starting FoodWasteWatch service at http://%s:%d", host, port)
    uvicorn.run("foodwastewatch.api.app:app", host=host, port=port, reload=False)
    return 0


def cmd_onboard(args: argparse.Namespace) -> int:
    """Onboard a client dataset, run fine-tuning layer, and export validation report."""
    import pandas as pd
    from foodwastewatch.adapt import tune_and_evaluate_client
    from foodwastewatch.onboarding import validate_and_clean_client_data

    client_name = args.client.strip()
    outlet_format = args.format.strip()
    file_path = Path(args.file)

    if not file_path.exists():
        logger.error("Client dataset file not found at: %s", file_path)
        return 1

    logger.info("Onboarding client '%s' (%s) from %s...", client_name, outlet_format, file_path)
    try:
        raw_df = pd.read_csv(file_path)
        clean_df, val_summary = validate_and_clean_client_data(raw_df, default_business_type=outlet_format)
    except Exception as exc:
        logger.error("Data validation failed: %s", exc)
        return 1

    try:
        profile = tune_and_evaluate_client(
            client_name=client_name,
            outlet_format=outlet_format,
            clean_df=clean_df,
            validation_summary=val_summary,
        )
    except Exception as exc:
        logger.error("Fine-tuning failed: %s", exc)
        return 1

    # Save demo onboarding report to reports/onboarding_demo.json
    onboarding_report_path = REPORTS_DIR / "onboarding_demo.json"
    with open(onboarding_report_path, "w", encoding="utf-8") as f:
        json.dump(profile, f, indent=2)

    logger.info("Onboarding report saved to %s", onboarding_report_path)

    # Print summary table
    print("=" * 72)
    print(" FoodWasteWatch — Client Onboarding & Adaptation Summary")
    print(f" Client : {profile['client_name']} ({profile['outlet_format']})")
    print(f" Period : {profile['data_period']['start']} to {profile['data_period']['end']} ({profile['distinct_days']} days, {profile['total_rows']} rows)")
    print(f" Heldout: {profile['held_out_days']} days ({profile['held_out_rows']} rows) evaluated out-of-sample")
    print("=" * 72)
    print(f"{'Task':<22} | {'Decision':<10} | {'Standard Score':<16} | {'Tuned Score':<16}")
    print("-" * 72)

    demand_m = profile["models_adapted"]["demand"]
    d_std = f"MAE={demand_m['held_out_metrics']['standard']['mae']:.2f}"
    d_tnd = f"MAE={demand_m['held_out_metrics']['tuned']['mae']:.2f}"
    print(f"{'Demand Forecaster':<22} | {demand_m['decision']:<10} | {d_std:<16} | {d_tnd:<16}")

    risk_m = profile["models_adapted"]["risk"]
    r_std = f"F1={risk_m['held_out_metrics']['standard']['macro_f1']:.2f}"
    r_tnd = f"F1={risk_m['held_out_metrics']['tuned']['macro_f1']:.2f}"
    print(f"{'Pre-Purchase Risk':<22} | {risk_m['decision']:<10} | {r_std:<16} | {r_tnd:<16}")

    waste_m = profile["models_adapted"]["waste"]
    w_std = f"MAE={waste_m['held_out_metrics']['standard']['mae']:.2f}"
    w_tnd = f"MAE={waste_m['held_out_metrics']['tuned']['mae']:.2f}"
    print(f"{'Waste Quantity':<22} | {waste_m['decision']:<10} | {w_std:<16} | {w_tnd:<16}")
    print("=" * 72)
    return 0


def cmd_refresh(args: argparse.Namespace) -> int:
    """Monthly refresh: incorporate logged records and re-adapt client model layer."""
    from foodwastewatch.adapt import check_client_update_available, list_onboarded_clients, update_client_from_logs

    if args.all:
        clients = list_onboarded_clients()
        if not clients:
            logger.info("No onboarded clients found to refresh.")
            return 0
        logger.info("Checking refresh eligibility for %d client(s)...", len(clients))
        for c in clients:
            slug = c["client_slug"]
            upd = check_client_update_available(slug)
            if not upd.get("update_available", False):
                logger.info("Skipping %s (%s): %s", c["client_name"], slug, upd.get("reason", "Criteria not met"))
                continue
            logger.info("Refreshing client: %s (%s)", c["client_name"], slug)
            try:
                prof = update_client_from_logs(slug)
                logger.info("Successfully refreshed %s. Total rows used: %d", prof["client_name"], prof["total_rows"])
            except Exception as exc:
                logger.error("Failed to refresh %s: %s", slug, exc)
        return 0

    if not args.client:
        logger.error("Please specify --client <slug> or --all.")
        return 1

    slug = args.client.strip().lower()
    logger.info("Refreshing client: %s...", slug)
    try:
        prof = update_client_from_logs(slug)
        logger.info("Successfully refreshed %s. Total rows: %d", prof["client_name"], prof["total_rows"])
        return 0
    except Exception as exc:
        logger.error("Failed to refresh client '%s': %s", slug, exc)
        return 1


def cmd_verify(args: argparse.Namespace) -> int:
    """Recompute every reported reliability number from heldout_predictions.csv and validation_relative_errors.csv."""
    import numpy as np
    import pandas as pd
    from foodwastewatch.config import CLIENTS_DATA_DIR, CLIENTS_MODELS_DIR, FOOD_CATEGORIES

    slug = args.client.strip().lower()
    prof_path = CLIENTS_MODELS_DIR / slug / "profile.json"
    held_path = CLIENTS_DATA_DIR / slug / "heldout_predictions.csv"
    val_path = CLIENTS_DATA_DIR / slug / "validation_relative_errors.csv"
    hist_path = CLIENTS_DATA_DIR / slug / "history.csv"

    for p in (prof_path, held_path, val_path, hist_path):
        if not p.exists():
            logger.error("Missing required file for verify: %s", p)
            return 1

    with open(prof_path, "r", encoding="utf-8") as f:
        prof = json.load(f)
    hdf = pd.read_csv(held_path)
    vdf = pd.read_csv(val_path)
    hist_df = pd.read_csv(hist_path)
    hist_df["Date"] = pd.to_datetime(hist_df["Date"])
    unique_dates = sorted(hist_df["Date"].dt.date.unique())
    split_date = unique_dates[int(np.floor(len(unique_dates) * 0.75))]
    train_df = hist_df[hist_df["Date"].dt.date < split_date]

    sl = float(prof["service_level"])
    rel = prof["client_reliability"]
    checks = []

    def chk(name: str, expected: float, actual: float) -> None:
        ok = abs(float(expected) - float(actual)) <= 1e-6
        checks.append((name, expected, actual, ok))

    # 1. Buffer percentile
    errs = vdf["relative_error"].to_numpy(dtype=float)
    if len(errs) >= 100 and prof["models_adapted"]["demand"]["decision"] == "tuned":
        calc_buf = round(max(0.0, float(np.quantile(errs, sl))) * 100.0, 2)
        chk("buffer_pct", prof["buffer_pct"], calc_buf)

    # 2. Demand metrics
    act_d = hdf["actual_demand"].to_numpy(dtype=float)
    tun_d = hdf["tuned_forecast"].to_numpy(dtype=float)
    raw_mae = float(np.mean(np.abs(act_d - tun_d)))
    raw_avg = float(np.mean(act_d))
    chk("demand.tuned_mae", rel["demand"]["tuned_mae"], round(raw_mae, 2))
    chk("demand.avg_actual_demand", rel["demand"]["avg_actual_demand"], round(raw_avg, 1))
    chk("demand.demand_err_pct", rel["demand"]["demand_err_pct"], round(100.0 * raw_mae / raw_avg, 1))
    chk("demand.demand_accuracy_pct", rel["demand"]["demand_accuracy_pct"], round(max(0.0, 100.0 - 100.0 * raw_mae / raw_avg), 1))

    # Naive MAE
    if "Business_Type" in train_df.columns and "Business_Type" in hdf.columns:
        means = train_df.groupby(["Business_Type", "Food_Category"])["Daily_Demand"].mean().to_dict()
        ov = float(train_df["Daily_Demand"].mean())
        n_pred = np.array([means.get((b, c), ov) for b, c in zip(hdf["Business_Type"], hdf["Food_Category"])])
    else:
        means = train_df.groupby("Food_Category")["Daily_Demand"].mean().to_dict()
        ov = float(train_df["Daily_Demand"].mean())
        n_pred = np.array([means.get(c, ov) for c in hdf["Food_Category"]])
    chk("demand.naive_mae", rel["demand"]["naive_mae"], round(float(np.mean(np.abs(act_d - n_pred))), 2))

    # 3. Coverage & suggested order at buffer
    calc_sug = np.ceil(tun_d * (1.0 + prof["buffer_pct"] / 100.0)).astype(int)
    cov_mask = calc_sug >= act_d
    calc_cov = round(float(np.mean(cov_mask) * 100.0), 1)
    calc_extra = round(float(np.mean(calc_sug[cov_mask] - act_d[cov_mask])), 1) if np.any(cov_mask) else 0.0
    chk("coverage.coverage_pct", rel["coverage"]["coverage_pct"], calc_cov)
    chk("coverage.avg_extra_units", rel["coverage"]["avg_extra_units"], calc_extra)
    chk("coverage.extra_pct_of_demand", rel["coverage"]["extra_pct_of_demand"], round(calc_extra / raw_avg * 100.0, 1))

    # 4. Waste warning
    act_r = hdf["actual_risk_level"].astype(str).to_numpy()
    pred_r = hdf["predicted_risk_level"].astype(str).to_numpy()
    mode_lvl = str(train_df["Waste_Level"].mode()[0])
    chk("waste_warning.risk_accuracy_pct", rel["waste_warning"]["risk_accuracy_pct"], round(float(np.mean(act_r == pred_r) * 100.0), 1))
    chk("waste_warning.mode_accuracy_pct", rel["waste_warning"]["mode_accuracy_pct"], round(float(np.mean(act_r == mode_lvl) * 100.0), 1))
    chk("waste_warning.num_actual_high", rel["waste_warning"]["num_actual_high"], int(np.sum(act_r == "High")))
    chk("waste_warning.num_flagged_high", rel["waste_warning"]["num_flagged_high"], int(np.sum((pred_r == "High") & (act_r == "High"))))
    chk("waste_warning.num_warned_high", rel["waste_warning"]["num_warned_high"], int(np.sum(pred_r == "High")))

    # 5. Per-category
    for item in rel["per_category"]:
        cat = item["category"]
        m = hdf["Food_Category"].astype(str).to_numpy() == cat
        c_act_d = act_d[m]
        c_tun_d = tun_d[m]
        c_avg = float(np.mean(c_act_d))
        c_mae = float(np.mean(np.abs(c_act_d - c_tun_d)))
        chk(f"cat.{cat}.avg_daily_demand", item["avg_daily_demand"], round(c_avg, 1))
        chk(f"cat.{cat}.typical_demand_error", item["typical_demand_error"], round(c_mae, 2))
        chk(f"cat.{cat}.demand_accuracy_pct", item["demand_accuracy_pct"], round(max(0.0, 100.0 - 100.0 * c_mae / c_avg), 1))
        c_act_w = hdf["actual_waste_units"].to_numpy(dtype=float)[m]
        c_pred_w = np.clip(hdf["predicted_waste_units"].to_numpy(dtype=float)[m], 0.0, None)
        chk(f"cat.{cat}.avg_waste_units", item["avg_waste_units"], round(float(np.mean(c_act_w)), 1))
        chk(f"cat.{cat}.typical_waste_error", item["typical_waste_error"], round(float(np.mean(np.abs(c_act_w - c_pred_w))), 2))

    all_ok = all(c[3] for c in checks)
    for name, exp, act, ok in checks:
        status_str = "PASS" if ok else "FAIL"
        print(f"  [{status_str}] {name:<36s} expected={exp} actual={act}")
    print(f"VERIFY {'PASS' if all_ok else 'FAIL'} ({sum(1 for c in checks if c[3])}/{len(checks)} checks passed)")
    return 0 if all_ok else 1


def cmd_history_study(args: argparse.Namespace) -> int:
    """Run dry-run learning curve study across k = 8, 16, 26, 39 weeks."""
    from foodwastewatch.adapt import run_history_study
    from foodwastewatch.config import SAMPLE_CLIENT_HISTORY_52W_PATH

    csv_path = Path(args.file) if args.file else SAMPLE_CLIENT_HISTORY_52W_PATH
    if not csv_path.exists():
        logger.error("History study file not found: %s", csv_path)
        return 1

    res = run_history_study(csv_path)
    out_path = REPORTS_DIR / "learning_curve.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=2)

    print(f"Learning curve saved to {out_path} (held-out: {res['held_out_rows']} rows / {res['held_out_days']} days)")
    print(f"{'Weeks':>5} | {'Rows':>5} | {'Buf%':>5} | {'Acc%':>5} | {'MAE':>5} | {'Naive':>5} | {'Cov%':>5} | {'Extra':>5} | {'Risk%':>5} | {'Mode%':>5}")
    print("-" * 78)
    for r in res["results"]:
        print(
            f"{r['weeks']:>5} | {r['training_rows']:>5} | {r['buffer_pct']:>5.1f} | "
            f"{r['demand_accuracy_pct']:>5.1f} | {r['typical_demand_error']:>5.2f} | {r['naive_error']:>5.2f} | "
            f"{r['coverage_pct']:>5.1f} | {r['avg_extra_units']:>5.1f} | "
            f"{r['waste_warning_accuracy_pct']:>5.1f} | {r['mode_accuracy_pct']:>5.1f}"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Construct CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="foodwastewatch",
        description="FoodWasteWatch — Perishable Demand & Waste Planning CLI",
    )
    subparsers = parser.add_subparsers(dest="subcommand", help="Operational action to perform")

    # train
    p_train = subparsers.add_parser("train", help="Train models and generate metrics")
    p_train.add_argument(
        "--mode",
        "-m",
        choices=["quick", "extensive", "QUICK", "EXTENSIVE"],
        default="extensive",
        help="Training mode budget: 'quick' (fast check) or 'extensive' (production calibration)",
    )
    p_train.set_defaults(func=cmd_train)

    # evaluate
    p_eval = subparsers.add_parser("evaluate", help="Print verified metrics report")
    p_eval.set_defaults(func=cmd_evaluate)

    # report
    p_rep = subparsers.add_parser("report", help="Synchronize README.md results from metrics.json")
    p_rep.set_defaults(func=cmd_report)

    # serve
    p_serve = subparsers.add_parser("serve", help="Launch FastAPI web service")
    p_serve.add_argument("--port", "-p", type=int, default=8000, help="Port to listen on (default 8000)")
    p_serve.add_argument("--host", type=str, default="127.0.0.1", help="Host interface (default 127.0.0.1)")
    p_serve.set_defaults(func=cmd_serve)

    # onboard
    p_onboard = subparsers.add_parser("onboard", help="Onboard client dataset and fine-tune models")
    p_onboard.add_argument("--client", "-c", type=str, required=True, help="Client name (e.g. 'Saffron & Cedar Kitchens')")
    p_onboard.add_argument("--format", "-f", type=str, default="Restaurant", help="Outlet format (default 'Restaurant')")
    p_onboard.add_argument("--file", type=str, required=True, help="Path to 8-week client history CSV")
    p_onboard.set_defaults(func=cmd_onboard)

    # refresh
    p_refresh = subparsers.add_parser("refresh", help="Refresh client models with accumulated operational records")
    p_refresh.add_argument("--client", "-c", type=str, default=None, help="Client slug to refresh")
    p_refresh.add_argument("--all", action="store_true", help="Refresh all onboarded clients")
    p_refresh.set_defaults(func=cmd_refresh)

    # update-from-logs (alias for refresh)
    p_upd = subparsers.add_parser("update-from-logs", help="Update client models from daily logs")
    p_upd.add_argument("--client", "-c", type=str, required=True, help="Client slug to update")
    p_upd.set_defaults(func=cmd_refresh, all=False)

    # verify
    p_verify = subparsers.add_parser("verify", help="Verify profile.json numbers against heldout_predictions.csv")
    p_verify.add_argument("--client", "-c", type=str, required=True, help="Client slug to verify")
    p_verify.set_defaults(func=cmd_verify)

    # history-study
    p_hs = subparsers.add_parser("history-study", help="Dry-run learning curve study across 8, 16, 26, 39 weeks")
    p_hs.add_argument("--file", "-f", type=str, default=None, help="Path to 52-week client CSV")
    p_hs.set_defaults(func=cmd_history_study)

    return parser


def main() -> int:
    parser = build_parser()
    if len(sys.argv) == 1:
        parser.print_help()
        return 0

    args = parser.parse_args()
    if hasattr(args, "func"):
        return args.func(args)
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
