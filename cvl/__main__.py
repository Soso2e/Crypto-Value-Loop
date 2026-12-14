"""CLI: python -m cvl collect | scan | report [--config PATH]"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from datetime import datetime, timezone

from . import collector, db as dbmod, risk, scanner
from .config import db_path, load_config
from .paper import PaperBroker


def _fmt_ts(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def cmd_collect(args) -> int:
    cfg = load_config(args.config)
    conn = dbmod.connect(db_path(cfg))
    summary = collector.collect_all(conn, cfg)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if summary["errors"]:
        print("errors:", summary["errors"], file=sys.stderr)
    return 0


def cmd_backfill(args) -> int:
    cfg = load_config(args.config)
    conn = dbmod.connect(db_path(cfg))
    targets = {"15m": args.target_15m, "1h": args.target_1h}
    combined = {"series": [], "total_new": 0, "errors": []}
    for interval, target in targets.items():
        sub_cfg = dict(cfg, intervals=[interval])
        s = collector.backfill_history(conn, sub_cfg, target)
        combined["series"].extend(s["series"])
        combined["total_new"] += s["total_new"]
        combined["errors"].extend(s["errors"])
    print(json.dumps(combined, ensure_ascii=False, indent=2))
    if combined["errors"]:
        print("errors:", combined["errors"], file=sys.stderr)
    return 0


def cmd_scan(args) -> int:
    cfg = load_config(args.config)
    conn = dbmod.connect(db_path(cfg))
    candidates = scanner.scan_all(conn, cfg)
    balance = float(cfg["paper"]["initial_balance_usdt"])
    broker = PaperBroker(conn, balance)
    print(f"candidates: {len(candidates)}")
    for cand in candidates:
        candles = dbmod.load_candles(conn, cand.symbol, cand.interval, limit=500)
        decision = risk.evaluate(cand, candles, broker.balance, cfg["risk"])
        if decision.approved:
            fill = broker.buy(cand, decision)
            dbmod.audit(conn, "approved", cand.symbol, cand.interval,
                        "risk_gate_passed", decision.to_dict())
            print(f"  APPROVED {cand.symbol} signals={cand.signals} "
                  f"notional={fill['notional']} price={cand.price}")
        else:
            dbmod.audit(conn, "rejected", cand.symbol, cand.interval,
                        "; ".join(decision.reasons), decision.to_dict())
            print(f"  REJECTED {cand.symbol} signals={cand.signals} "
                  f"reasons={decision.reasons}")
    return 0


def cmd_backtest(args) -> int:
    from . import backtest
    cfg = load_config(args.config)
    out_dir = Path(cfg["_project_root"]) / "results"
    report = backtest.run_all(cfg, out_dir=out_dir)
    print(f"{'strategy':24s} {'train_pnl':>10s} {'test_pnl':>10s} {'test_trades':>11s} "
          f"{'test_win%':>9s} {'test_exp':>9s} {'test_DD%':>9s}")
    for name, a in report["strategies"].items():
        print(f"{name:24s} {a['train_net_pnl']:10.2f} {a['test_net_pnl']:10.2f} "
              f"{a['test_trades']:11d} {a['test_win_rate']:9.1%} "
              f"{a['test_expectancy']:9.2f} {a['test_max_drawdown_pct']:9.2%}")
    print(f"\nresults written to {out_dir}/backtest_results.json and backtest_report.md")
    return 0


def cmd_run_once(args) -> int:
    from . import dashboard as dashmod, runner
    cfg = load_config(args.config)
    conn = dbmod.connect(db_path(cfg))
    summary = runner.run_once(conn, cfg, do_collect=not args.no_collect)
    out = dashmod.generate_dashboard(
        conn, cfg, cfg.get("runner", {}).get("dashboard_path", "dashboard.html"))
    summary["dashboard"] = str(out)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def cmd_dashboard(args) -> int:
    from . import dashboard as dashmod
    cfg = load_config(args.config)
    conn = dbmod.connect(db_path(cfg))
    out = dashmod.generate_dashboard(
        conn, cfg, cfg.get("runner", {}).get("dashboard_path", "dashboard.html"))
    print(f"dashboard written to {out}")
    return 0


def cmd_ablation(args) -> int:
    from . import ablation
    cfg = load_config(args.config)
    out_dir = Path(cfg["_project_root"]) / "results"
    report = ablation.run_ablation(cfg, out_dir=out_dir)
    for name, a in report["pooled_test"].items():
        print(f"{name:18s} pnl={a['net_pnl']:10.2f} trades={a['trades']:4d} "
              f"win={a['win_rate']:.1%} rejections={a['rejections']} "
              f"(15m: {a['rejections_15m']})")
    print(f"\nresults written to {out_dir}/ablation_step3.json and ablation_step3.md")
    return 0


def cmd_cycle2(args) -> int:
    from . import cycle2
    cfg = load_config(args.config)
    out_dir = Path(cfg["_project_root"]) / "results"
    report = cycle2.run_cycle2(cfg, out_dir=out_dir)
    for name, v in report["variants"].items():
        print(f"{name:22s} pnl={v['net_pnl']:10.2f} trades={v['trades']:4d} "
              f"win={v['win_rate']:.1%} rejections={v['rejections']}")
    for vd in report["verdicts"]:
        print(f"verdict {vd['variant']} vs {vd['baseline']}: "
              f"delta={vd['pnl_delta']:+.2f} trade_ratio={vd['trade_ratio']} "
              f"adopt_candidate={vd['adopt_candidate']}")
    print(f"\nresults written to {out_dir}/cycle2.json and cycle2.md")
    return 0


def cmd_cycle3(args) -> int:
    from . import cycle3
    cfg = load_config(args.config)
    out_dir = Path(cfg["_project_root"]) / "results"
    report = cycle3.run_cycle3(cfg, out_dir=out_dir)
    for name, v in report["variants"].items():
        print(f"{name:24s} pnl={v['net_pnl']:10.2f} trades={v['trades']:4d} "
              f"win={v['win_rate']:.1%} expectancy={v['expectancy']:.2f} "
              f"rejections={v['rejections']}")
    for vd in report["verdicts"]:
        print(f"verdict {vd['hypothesis']}: {vd}")
    print(f"\nresults written to {out_dir}/cycle3.json and cycle3.md")
    return 0


def cmd_cycle4(args) -> int:
    from . import cycle4
    cfg = load_config(args.config)
    out_dir = Path(cfg["_project_root"]) / "results"
    report = cycle4.run_cycle4(cfg, out_dir=out_dir)
    for name, v in report["variants"].items():
        print(f"{name:32s} pnl={v['net_pnl']:10.2f} trades={v['trades']:4d} "
              f"win={v['win_rate']:.1%} expectancy={v['expectancy']:.2f} "
              f"worstDD={v['worst_symbol_dd_pct']:.1%} "
              f"nonneg={v['symbols_nonnegative']}/6")
    print(f"criteria_checks={report['criteria_checks']} "
          f"adopt_live={report['adopt_live']}")
    print(f"results written to {out_dir}/cycle4.json and cycle4.md")
    return 0


def cmd_cycle5(args) -> int:
    from . import cycle5
    cfg = load_config(args.config)
    out_dir = Path(cfg["_project_root"]) / "results"
    report = cycle5.run_cycle5(cfg, out_dir=out_dir)
    for name, v in report["variants"].items():
        print(f"{name:22s} pnl={v['net_pnl']:10.2f} trades={v['trades']:4d} "
              f"win={v['win_rate']:.1%} DD={v['max_drawdown_pct']:.1%} "
              f"maxGross={v['max_gross_pct']:.1%} final={v['final_balance']}")
    print(f"criteria_checks={report['criteria_checks']} "
          f"adopt_cap_live={report['adopt_cap_live']}")
    print(f"results written to {out_dir}/cycle5.json and cycle5.md")
    return 0


def cmd_cycle6(args) -> int:
    from . import cycle6
    cfg = load_config(args.config)
    out_dir = Path(cfg["_project_root"]) / "results"
    report = cycle6.run_cycle6(cfg, out_dir=out_dir)
    for name, v in report["variants"].items():
        print(f"{name:22s} pnl={v['net_pnl']:10.2f} trades={v['trades']:4d} "
              f"win={v['win_rate']:.1%} DD={v['max_drawdown_pct']:.1%} "
              f"Sharpe={v['sharpe_ann']} Calmar={v['calmar']} "
              f"final={v['final_balance']}")
    print(f"criteria_checks={report['criteria_checks']} "
          f"adopt_live={report['adopt_live']}")
    print(f"results written to {out_dir}/cycle6.json and cycle6.md")
    return 0


def cmd_cycle7(args) -> int:
    from . import cycle7
    cfg = load_config(args.config)
    out_dir = Path(cfg["_project_root"]) / "results"
    report = cycle7.run_cycle7(cfg, out_dir=out_dir)
    for half in ("train", "test"):
        c = report["baseline"][half]
        print(f"baseline {half}: pnl={c['net_pnl']} trades={c['trades']} "
              f"win={c['win_rate']:.1%} expectancy={c['expectancy']}")
        for label, cell in report["decomposition"][half].items():
            print(f"  {label:7s} trades={cell['trades']:4d} "
                  f"win={cell['win_rate']:.1%} pnl={cell['net_pnl']:10.2f} "
                  f"expectancy={cell['expectancy']}")
    print(f"concentration_in_down={report['concentration_in_down_regime']} "
          f"verdict={report['verdict']}")
    print(f"results written to {out_dir}/cycle7.json and cycle7.md")
    return 0


def cmd_cycle8(args) -> int:
    from . import cycle8
    cfg = load_config(args.config)
    out_dir = Path(cfg["_project_root"]) / "results"
    report = cycle8.run_cycle8(cfg, out_dir=out_dir)
    for name, v in report["variants"].items():
        print(f"{name:16s} pnl={v['net_pnl']:10.2f} trades={v['trades']:4d} "
              f"win={v['win_rate']:.1%} DD={v['max_drawdown_pct']:.1%} "
              f"Sharpe={v['sharpe_ann']} Calmar={v['calmar']} "
              f"final={v['final_balance']}")
    print(f"folds_dd_not_worse={report['folds_dd_not_worse']}/6 "
          f"folds_pnl_not_worse={report['folds_pnl_not_worse']}/6")
    print(f"criteria_checks={report['criteria_checks']} "
          f"adopt_filter_live={report['adopt_filter_live']}")
    print(f"results written to {out_dir}/cycle8.json and cycle8.md")
    return 0


def cmd_cycle9(args) -> int:
    from . import cycle9
    cfg = load_config(args.config)
    out_dir = Path(cfg["_project_root"]) / "results"
    report = cycle9.run_cycle9(cfg, out_dir=out_dir)
    for name, v in report["variants"].items():
        print(f"{name:16s} pnl={v['net_pnl']:10.2f} trades={v['trades']:4d} "
              f"win={v['win_rate']:.1%} DD={v['max_drawdown_pct']:.1%} "
              f"Sharpe={v['sharpe_ann']} Calmar={v['calmar']} "
              f"taper_shrinks={v['taper_shrinks']} "
              f"final={v['final_balance']}")
    print(f"folds_dd_not_worse={report['folds_dd_not_worse']}/6 "
          f"folds_pnl_not_worse={report['folds_pnl_not_worse']}/6")
    dsr = report["deflated_sharpe"]
    for key in ("at_ledger_n", "sensitivity_n50", "sensitivity_n100"):
        d = dsr[key]
        print(f"DSR N={d['n_trials']}: sharpe_ann={d['sharpe_ann']} "
              f"null_max_ann={d['expected_max_sharpe_null_ann']} "
              f"psr={d['psr_vs_zero']} dsr={d['dsr']}")
    print(f"criteria_checks={report['criteria_checks']} "
          f"adopt_taper_live={report['adopt_taper_live']}")
    print(f"results written to {out_dir}/cycle9.json and cycle9.md")
    return 0


def cmd_report(args) -> int:
    cfg = load_config(args.config)
    conn = dbmod.connect(db_path(cfg))
    s = dbmod.stats(conn)
    print(f"candles_total: {s['candles_total']}")
    for row in s["by_symbol_interval"]:
        print(f"  {row['symbol']:10s} {row['interval']:4s} n={row['n']:4d} "
              f"latest={_fmt_ts(row['latest_open_time'])}")
    print(f"audit_total: {s['audit_total']}  by_type={s['audit_by_type']}")
    print(f"paper_trades: {s['paper_trades']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="cvl", description="Crypto Value Loop (paper-only)")
    ap.add_argument("--config", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("collect").set_defaults(fn=cmd_collect)
    bf = sub.add_parser("backfill")
    bf.add_argument("--target-15m", type=int, default=6000)
    bf.add_argument("--target-1h", type=int, default=5000)
    bf.set_defaults(fn=cmd_backfill)
    sub.add_parser("scan").set_defaults(fn=cmd_scan)
    sub.add_parser("backtest").set_defaults(fn=cmd_backtest)
    ro = sub.add_parser("run-once")
    ro.add_argument("--no-collect", action="store_true",
                    help="skip market-data refresh (tests / offline)")
    ro.set_defaults(fn=cmd_run_once)
    sub.add_parser("dashboard").set_defaults(fn=cmd_dashboard)
    sub.add_parser("ablation").set_defaults(fn=cmd_ablation)
    sub.add_parser("cycle2").set_defaults(fn=cmd_cycle2)
    sub.add_parser("cycle3").set_defaults(fn=cmd_cycle3)
    sub.add_parser("cycle4").set_defaults(fn=cmd_cycle4)
    sub.add_parser("cycle5").set_defaults(fn=cmd_cycle5)
    sub.add_parser("cycle6").set_defaults(fn=cmd_cycle6)
    sub.add_parser("cycle7").set_defaults(fn=cmd_cycle7)
    sub.add_parser("cycle8").set_defaults(fn=cmd_cycle8)
    sub.add_parser("cycle9").set_defaults(fn=cmd_cycle9)
    sub.add_parser("report").set_defaults(fn=cmd_report)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
