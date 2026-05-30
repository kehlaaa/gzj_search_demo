#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
召回率测试脚本 — 四种开关组合对比
自动测试以下 4 种组合，并输出对比汇总表：
  ① only_text=OFF  dedupe=OFF
  ② only_text=OFF  dedupe=ON
  ③ only_text=ON   dedupe=OFF
  ④ only_text=ON   dedupe=ON
"""

import csv
import json
import sys
import time
from pathlib import Path
from itertools import product as cartesian

import requests

# ========== 配置 ==========
SERVER_URL = "http://192.168.31.7:8084"
SEARCH_ENDPOINT = f"{SERVER_URL}/api/search"
ANSWER_FILE = "/mnt/hc/code/openclaw/work/workspace/project/gzj_260312/gzj_search_demo/tests/exam_answer.txt"
OUTPUT_DIR = "/mnt/hc/code/openclaw/work/workspace/project/gzj_260312/gzj_search_demo/tests/res"
TOPK_LEVELS = [10, 20, 50, 100, 200]
REQUEST_TOPK = max(TOPK_LEVELS) * 1
TIMEOUT = 60
RETRY = 2

# 四种组合
COMBOS = [
    {"only_text_search": False, "dedupe_by_pid": False, "label": "text_OFF_dedupe_OFF"},
    {"only_text_search": False, "dedupe_by_pid": True,  "label": "text_OFF_dedupe_ON"},
    {"only_text_search": True,  "dedupe_by_pid": False, "label": "text_ON_dedupe_OFF"},
    {"only_text_search": True,  "dedupe_by_pid": True,  "label": "text_ON_dedupe_ON"},
]


# ========== 工具函数 ==========
def strip_ext(name: str) -> str:
    if not name:
        return ""
    name = str(name).strip()
    for ext in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif", ".webp"):
        if name.lower().endswith(ext):
            return name[: -len(ext)]
    return name


def load_cases(path: str):
    cases = []
    with open(path, "r", encoding="utf-8") as f:
        for line_no, raw in enumerate(f, 1):
            line = raw.strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) < 5:
                print(f"[WARN] 第 {line_no} 行字段不足 5 个，跳过: {line!r}")
                continue
            case_id, q_pid, q_img, a_pid, a_img = parts[:5]
            cases.append({
                "case_id": case_id,
                "query_pid": q_pid,
                "query_img": q_img,
                "answer_pid": a_pid,
                "answer_img": a_img,
            })
    return cases


def call_search(pid: str, image_name: str, top_k: int,
                only_text_search: bool, dedupe_by_pid: bool):
    payload = {
        "pid": pid,
        "image_name": image_name,
        "top_k": top_k,
        "only_text_search": only_text_search,
        "dedupe_by_pid": dedupe_by_pid,
    }
    last_err = None
    for attempt in range(RETRY + 1):
        try:
            resp = requests.post(SEARCH_ENDPOINT, json=payload, timeout=TIMEOUT)
            if resp.status_code != 200:
                last_err = f"HTTP {resp.status_code}: {resp.text[:200]}"
                continue
            data = resp.json()
            if not data.get("success"):
                last_err = f"success=false, detail={data.get('detail')}"
                continue
            return data.get("data", []) or []
        except Exception as e:
            last_err = repr(e)
            time.sleep(0.5)
    print(f"  [ERROR] 检索失败 pid={pid} img={image_name}: {last_err}")
    return None


def find_hit_rank(results, answer_pid: str, answer_img: str):
    pid_rank = None
    both_rank = None
    ans_img_norm = strip_ext(answer_img)
    for idx, r in enumerate(results, 1):
        r_pid = str(r.get("pid") or r.get("app_number") or r.get("PID") or "").strip()
        r_img_raw = str(r.get("image_name") or "").strip()
        r_img_norm = strip_ext(r_img_raw)
        if r_pid == answer_pid:
            if pid_rank is None:
                pid_rank = idx
            if r_img_norm == ans_img_norm and both_rank is None:
                both_rank = idx
        if pid_rank is not None and both_rank is not None:
            break
    return pid_rank, both_rank


def run_one_combo(cases, combo):
    """针对单个开关组合跑全部用例，返回 (detail_rows, pid_hits, both_hits, failed)"""
    label = combo["label"]
    ots = combo["only_text_search"]
    dup = combo["dedupe_by_pid"]
    total = len(cases)

    print(f"\n{'='*90}")
    print(f"  组合: {label}  (only_text_search={ots}, dedupe_by_pid={dup})")
    print(f"{'='*90}")

    detail_rows = []
    pid_hits  = {k: 0 for k in TOPK_LEVELS}
    both_hits = {k: 0 for k in TOPK_LEVELS}
    failed = 0

    for i, c in enumerate(cases, 1):
        print(f"  [{i:>2}/{total}] case={c['case_id']:<3} "
              f"query_pid={c['query_pid']} query_img={c['query_img']}", end="")

        results = call_search(
            c["query_pid"], c["query_img"], REQUEST_TOPK,
            only_text_search=ots, dedupe_by_pid=dup,
        )
        if results is None:
            failed += 1
            detail_rows.append({
                **c, "pid_rank": "", "both_rank": "",
                "returned": 0, "error": "request_failed",
                **{f"pid_top{k}": 0 for k in TOPK_LEVELS},
                **{f"both_top{k}": 0 for k in TOPK_LEVELS},
            })
            print("  ✕ FAILED")
            continue

        pid_rank, both_rank = find_hit_rank(results, c["answer_pid"], c["answer_img"])

        row = {
            **c,
            "pid_rank": pid_rank if pid_rank is not None else "",
            "both_rank": both_rank if both_rank is not None else "",
            "returned": len(results),
            "error": "",
        }
        for k in TOPK_LEVELS:
            p_hit = 1 if (pid_rank is not None and pid_rank <= k) else 0
            b_hit = 1 if (both_rank is not None and both_rank <= k) else 0
            row[f"pid_top{k}"] = p_hit
            row[f"both_top{k}"] = b_hit
            pid_hits[k]  += p_hit
            both_hits[k] += b_hit
        detail_rows.append(row)

        pr = f"rank={pid_rank}" if pid_rank else "MISS"
        br = f"rank={both_rank}" if both_rank else "MISS"
        print(f"  返回={len(results):>3}  PID:{pr:<10}  PID+IMG:{br}")

    return detail_rows, pid_hits, both_hits, failed


def write_detail_csv(detail_rows, pid_hits, both_hits, total, output_path):
    fieldnames = [
        "case_id", "query_pid", "query_img", "answer_pid", "answer_img",
        "returned", "pid_rank", "both_rank", "error",
        *[f"pid_top{k}" for k in TOPK_LEVELS],
        *[f"both_top{k}" for k in TOPK_LEVELS],
    ]
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(detail_rows)
        writer.writerow({})
        summary_pid = {"case_id": "SUMMARY_PID_HIT"}
        summary_both = {"case_id": "SUMMARY_PID+IMG_HIT"}
        for k in TOPK_LEVELS:
            valid = total
            summary_pid[f"pid_top{k}"] = f"{pid_hits[k]}/{valid} ({pid_hits[k]/valid*100:.1f}%)" if valid else ""
            summary_both[f"both_top{k}"] = f"{both_hits[k]}/{valid} ({both_hits[k]/valid*100:.1f}%)" if valid else ""
        writer.writerow(summary_pid)
        writer.writerow(summary_both)


def print_summary_table(all_stats, total):
    """打印四种组合的对比汇总表"""
    print("\n")
    print("=" * 100)
    print("  四种组合召回率对比汇总")
    print("=" * 100)

    # 表头
    col_w = 14
    header = f"{'组合':<28}" + "".join(f"{'Top-'+str(k):>{col_w}}" for k in TOPK_LEVELS)
    print(header)
    print("-" * len(header))

    for stat in all_stats:
        label = stat["label"]
        # PID 行
        row = f"  {label:<26}"
        for k in TOPK_LEVELS:
            cnt = stat["pid_hits"][k]
            rate = cnt / total * 100 if total else 0
            row += f"{cnt:>4}/{total:<3} {rate:>5.1f}%"
        print(f"{row}  [PID]")

        # PID+IMG 行
        row2 = f"  {'':26}"
        for k in TOPK_LEVELS:
            cnt = stat["both_hits"][k]
            rate = cnt / total * 100 if total else 0
            row2 += f"{cnt:>4}/{total:<3} {rate:>5.1f}%"
        print(f"{row2}  [PID+IMG]")
        print()


def write_comparison_csv(all_stats, total, output_path):
    """输出一张横向对比 CSV"""
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for stat in all_stats:
        label = stat["label"]
        row_pid = {"combo": label, "metric": "PID"}
        row_both = {"combo": label, "metric": "PID+IMG"}
        for k in TOPK_LEVELS:
            valid = total
            p = stat["pid_hits"][k]
            b = stat["both_hits"][k]
            row_pid[f"top{k}"] = f"{p}/{valid} ({p/valid*100:.1f}%)" if valid else ""
            row_both[f"top{k}"] = f"{b}/{valid} ({b/valid*100:.1f}%)" if valid else ""
        rows.append(row_pid)
        rows.append(row_both)

    fieldnames = ["combo", "metric"] + [f"top{k}" for k in TOPK_LEVELS]
    with open(output_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


# ========== 主流程 ==========
def main():
    cases = load_cases(ANSWER_FILE)
    total = len(cases)
    print(f"\n加载测试用例：{total} 条")
    print(f"接口地址：{SEARCH_ENDPOINT}")
    print(f"统一请求 top_k={REQUEST_TOPK}，本地截取 {TOPK_LEVELS}")
    print(f"共 {len(COMBOS)} 种组合待测试")

    all_stats = []

    for combo in COMBOS:
        detail_rows, pid_hits, both_hits, failed = run_one_combo(cases, combo)

        # 每个组合各写一份明细 CSV
        detail_csv = f"{OUTPUT_DIR}/recall_detail_{combo['label']}.csv"
        write_detail_csv(detail_rows, pid_hits, both_hits, total, detail_csv)
        print(f"  明细已保存: {detail_csv}")

        all_stats.append({
            "label": combo["label"],
            "pid_hits": pid_hits,
            "both_hits": both_hits,
            "failed": failed,
        })

    # 汇总
    print_summary_table(all_stats, total)

    # 输出对比 CSV
    comparison_csv = f"{OUTPUT_DIR}/recall_comparison.csv"
    write_comparison_csv(all_stats, total, comparison_csv)
    print(f"对比汇总已保存: {comparison_csv}")


if __name__ == "__main__":
    main()
