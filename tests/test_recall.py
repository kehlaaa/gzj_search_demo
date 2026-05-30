#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
召回率测试脚本
调用 /api/search 接口，统计 Top-10/20/50/100/200 在两种口径下的召回率：
  (1) PID 命中      —— 结果中存在与答案 pid 相同的记录
  (2) PID+图片名命中 —— 结果中 pid 与 image_name 均匹配
"""

import csv
import json
import sys
import time
from pathlib import Path

import requests

# ========== 配置 ==========
SERVER_URL = "http://10.0.0.82:8084"
SEARCH_ENDPOINT = f"{SERVER_URL}/api/search"
ANSWER_FILE = "/mnt/tmp/hc/code/gzj_search_demo/tests/exam_answer.txt"
OUTPUT_CSV = "/mnt/tmp/hc/code/gzj_search_demo/tests/res/recall_detail.csv"
TOPK_LEVELS = [10, 20, 50, 100, 200]
REQUEST_TOPK = max(TOPK_LEVELS)*5  # 一次请求拉满 200，本地截取
TIMEOUT = 60  # 单次请求超时秒数
RETRY = 2     # 失败重试次数


# ========== 工具函数 ==========
def strip_ext(name: str) -> str:
    """去掉图片后缀，方便比对。答案集本身就不带后缀。"""
    if not name:
        return ""
    name = str(name).strip()
    # 常见图片后缀
    for ext in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif", ".webp"):
        if name.lower().endswith(ext):
            return name[: -len(ext)]
    return name


def load_cases(path: str):
    """
    解析考题答案文件。
    行格式：序号 query_pid query_img answer_pid answer_img
    """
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


def call_search(pid: str, image_name: str, top_k: int):
    """调用检索接口，返回 results 列表；失败返回 None。"""
    payload = {"pid": pid, "image_name": image_name, "top_k": top_k}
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
    """
    在结果列表中查找命中位置（1-based rank）。
    返回 (pid_rank, both_rank)：
      - pid_rank: 第一个 pid 匹配的位置（没命中返回 None）
      - both_rank: 第一个 pid+img 都匹配的位置（没命中返回 None）
    """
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

        # 两个都找到了就可以停
        if pid_rank is not None and both_rank is not None:
            break

    return pid_rank, both_rank


# ========== 主流程 ==========
def main():
    cases = load_cases(ANSWER_FILE)
    total = len(cases)
    print(f"\n加载测试用例：{total} 条")
    print(f"接口地址：{SEARCH_ENDPOINT}")
    print(f"统一请求 top_k={REQUEST_TOPK}，本地截取 {TOPK_LEVELS}")
    print("=" * 90)

    # 明细表：每条用例一行，记录两种口径下的命中 rank
    detail_rows = []
    # 用于统计：每个 k 下命中数
    pid_hits  = {k: 0 for k in TOPK_LEVELS}
    both_hits = {k: 0 for k in TOPK_LEVELS}
    failed = 0

    for i, c in enumerate(cases, 1):
        print(f"[{i:>2}/{total}] case={c['case_id']:<3} "
              f"query_pid={c['query_pid']} query_img={c['query_img']}")

        results = call_search(c["query_pid"], c["query_img"], REQUEST_TOPK)
        if results is None:
            failed += 1
            detail_rows.append({
                **c,
                "pid_rank": "",
                "both_rank": "",
                "returned": 0,
                "error": "request_failed",
                **{f"pid_top{k}": 0 for k in TOPK_LEVELS},
                **{f"both_top{k}": 0 for k in TOPK_LEVELS},
            })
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

        # 即时打印命中信息，方便观察
        pr = f"rank={pid_rank}" if pid_rank else "MISS"
        br = f"rank={both_rank}" if both_rank else "MISS"
        print(f"        返回={len(results):>3}  PID命中:{pr:<10}  PID+IMG命中:{br}")

    # ========== 汇总 ==========
    print("\n" + "=" * 90)
    print(f"测试完成：成功 {total - failed} / {total}，失败 {failed}")
    print("=" * 90)

    valid = total  # 分母用总数（失败的计 0 命中）；如果想用成功数，改成 total - failed
    # 表头
    header = f"{'Top-K':<8}" + "".join(f"{'Top-'+str(k):>14}" for k in TOPK_LEVELS)
    print(header)
    print("-" * len(header))

    row1 = f"{'PID':<8}"
    for k in TOPK_LEVELS:
        rate = pid_hits[k] / valid if valid else 0.0
        row1 += f"{pid_hits[k]:>4}/{valid:<3} {rate*100:>5.1f}%"
    print(row1)

    row2 = f"{'PID+IMG':<8}"
    for k in TOPK_LEVELS:
        rate = both_hits[k] / valid if valid else 0.0
        row2 += f"{both_hits[k]:>4}/{valid:<3} {rate*100:>5.1f}%"
    print(row2)

    print("=" * 90)

    # ========== 写 CSV ==========
    fieldnames = [
        "case_id", "query_pid", "query_img", "answer_pid", "answer_img",
        "returned", "pid_rank", "both_rank", "error",
        *[f"pid_top{k}" for k in TOPK_LEVELS],
        *[f"both_top{k}" for k in TOPK_LEVELS],
    ]
    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(detail_rows)

        # 底部追加汇总行
        writer.writerow({})
        summary_pid = {"case_id": "SUMMARY_PID_HIT"}
        summary_both = {"case_id": "SUMMARY_PID+IMG_HIT"}
        for k in TOPK_LEVELS:
            summary_pid[f"pid_top{k}"] = f"{pid_hits[k]}/{valid} ({pid_hits[k]/valid*100:.1f}%)" if valid else ""
            summary_both[f"both_top{k}"] = f"{both_hits[k]}/{valid} ({both_hits[k]/valid*100:.1f}%)" if valid else ""
        writer.writerow(summary_pid)
        writer.writerow(summary_both)

    print(f"\n详细结果已保存至: {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
