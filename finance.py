"""
Finance P1: budget split (Lagos-adjusted), pay-yourself-first on salary day, emergency fund, savings goals, bill reminders.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from claude_client import build_system_prompt, chat
from db import get_finance, get_profile, update_finance


# Lagos-style allocation: needs 50%, wants 30%, savings 15%, investment 5% (until emergency fund built)
DEFAULT_SPLIT = {"needs_pct": 50, "wants_pct": 30, "savings_pct": 15, "investment_pct": 5}


def compute_budget_split(monthly_salary_ngn: float) -> dict[str, Any]:
    """Compute allocation in Naira. Emergency fund target = 3 months of needs."""
    needs = round(monthly_salary_ngn * DEFAULT_SPLIT["needs_pct"] / 100)
    wants = round(monthly_salary_ngn * DEFAULT_SPLIT["wants_pct"] / 100)
    savings = round(monthly_salary_ngn * DEFAULT_SPLIT["savings_pct"] / 100)
    investment = round(monthly_salary_ngn * DEFAULT_SPLIT["investment_pct"] / 100)
    emergency_target = needs * 3  # 3 months
    return {
        "needs_ngn": needs,
        "wants_ngn": wants,
        "savings_ngn": savings,
        "investment_ngn": investment,
        "emergency_fund_target": emergency_target,
        "split_pct": DEFAULT_SPLIT,
    }


def get_pay_yourself_first_message(user_id: str) -> str:
    """On salary day: what to move first, what remains spendable."""
    fin = get_finance(user_id)
    profile = get_profile(user_id)
    if not fin or not fin.get("monthly_salary_ngn"):
        return "Set your salary in /start to get pay-yourself-first reminders."
    salary = float(fin["monthly_salary_ngn"])
    split = fin.get("budget_split_json") or compute_budget_split(salary)
    emergency_target = split.get("emergency_fund_target") or salary * 0.5 * 3
    emergency_current = float(fin.get("emergency_fund_current") or 0)
    savings_ngn = split.get("savings_ngn") or round(salary * 0.15)
    investment_ngn = split.get("investment_ngn") or round(salary * 0.05)
    # Build message
    lines = ["Pay yourself first — move these before spending:", ""]
    if emergency_current < emergency_target:
        top_up = min(savings_ngn, round(emergency_target - emergency_current))
        lines.append(f"• Emergency fund: ₦{top_up:,}")
    lines.append(f"• Savings: ₦{savings_ngn:,}")
    lines.append(f"• Investment: ₦{investment_ngn:,}")
    spendable = salary - savings_ngn - investment_ngn
    if emergency_current < emergency_target:
        spendable -= min(savings_ngn, round(emergency_target - emergency_current))
    lines.append(f"\nWhat remains spendable: ₦{round(spendable):,}")
    return "\n".join(lines)


def bills_due_in_3_days(today: date) -> list[tuple[dict, dict]]:
    """Return list of (user, bill) for bills due in 3 days (due_day = today + 3)."""
    from db import get_supabase
    sb = get_supabase()
    day = today.day
    target_day = day + 3
    if target_day > 28:
        target_day = target_day - 28
    bills = sb.table("bills").select("*").eq("due_day", target_day).execute()
    if not bills.data:
        return []
    out = []
    for b in bills.data:
        u = sb.table("users").select("id, telegram_id").eq("id", b["user_id"]).single().execute()
        if u.data:
            out.append((u.data, b))
    return out
