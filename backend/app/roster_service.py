"""Printable account roster.

The roster is deliberately print-first rather than a screen table: an A4 page
holds about 60 students when credentials are laid out two per row, class by
class, with the header repeating on every page. Administrators print the same
document for one class or for the current filter.
"""

from __future__ import annotations

from datetime import datetime
from html import escape
from typing import Any

_ROLE_ORDER = {"teacher": 0, "student": 1, "school_admin": 2}
_ROLE_LABEL = {"teacher": "师", "student": "生", "school_admin": "管"}

_STYLE = """
/* Do not pin a paper orientation here: it overrides the orientation the
   operator picks in the browser print dialog. `auto` keeps the printer's
   paper choice and lets 纵向/横向 take effect. Widths are percentages so the
   same two-column table fills either orientation. */
@page { size: auto; margin: 8mm; }
* { box-sizing: border-box; }
body {
  margin: 0;
  color: #111;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans SC", "Microsoft YaHei", sans-serif;
  font-size: 11px;
}
h1 { font-size: 14px; margin: 0 0 2px; }
.meta { color: #555; font-size: 9px; margin: 0 0 6px; }
.class-block { margin: 0 0 6px; }
.class-title {
  font-size: 11px;
  font-weight: 700;
  margin: 0 0 2px;
  page-break-after: avoid;
}
table { width: 100%; border-collapse: collapse; table-layout: fixed; }
thead { display: table-header-group; }
tr { page-break-inside: avoid; }
th, td {
  border: 1px solid #999;
  padding: 1px 3px;
  line-height: 1.2;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
th { background: #f0f0f0; font-size: 9px; font-weight: 600; }
td { font-size: 10px; }
.idx { width: 2.5%; text-align: center; color: #666; }
.name { width: 12.5%; }
.user { width: 19%; }
.pwd { width: 13%; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; }
.role { width: 2.5%; text-align: center; }
.sep { width: 1%; border: none; padding: 0; }
.hr { color: #92400e; font-size: 9px; margin-left: 1mm; }
.empty { border: none; }
@media print { body { -webkit-print-color-adjust: exact; print-color-adjust: exact; } }
"""


def _cell_student(entry: dict[str, Any] | None, index: int | None) -> str:
    if entry is None:
        return (
            '<td class="empty"></td><td class="empty"></td>'
            '<td class="empty"></td><td class="empty"></td>'
            '<td class="empty"></td>'
        )
    name = escape(str(entry.get("real_name") or ""))
    if entry.get("is_homeroom"):
        name += '<span class="hr">班主任</span>'
    role = _ROLE_LABEL.get(str(entry.get("role") or ""), "")
    return (
        f'<td class="idx">{index}</td>'
        f'<td class="name">{name}</td>'
        f'<td class="user">{escape(str(entry.get("username") or ""))}</td>'
        f'<td class="pwd">{escape(str(entry.get("password") or ""))}</td>'
        f'<td class="role">{role}</td>'
    )


def _pair_row(left: dict[str, Any] | None, right: dict[str, Any] | None, n: int) -> str:
    return (
        '<tr class="pair">'
        + _cell_student(left, n)
        + '<td class="sep"></td>'
        + _cell_student(right, n + 1 if right is not None else None)
        + "</tr>"
    )


def _class_table(entries: list[dict[str, Any]]) -> str:
    head = (
        "<thead><tr>"
        '<th class="idx">#</th><th class="name">姓名</th>'
        '<th class="user">用户名</th><th class="pwd">密码</th><th class="role">身份</th>'
        '<th class="sep"></th>'
        '<th class="idx">#</th><th class="name">姓名</th>'
        '<th class="user">用户名</th><th class="pwd">密码</th><th class="role">身份</th>'
        "</tr></thead>"
    )
    rows = []
    for i in range(0, len(entries), 2):
        left = entries[i]
        right = entries[i + 1] if i + 1 < len(entries) else None
        rows.append(_pair_row(left, right, i + 1))
    return f"<table>{head}<tbody>{''.join(rows)}</tbody></table>"


def render_roster_html(
    entries: list[dict[str, Any]],
    *,
    title: str = "账号名单",
    subtitle: str = "",
) -> str:
    """Render a compact A4 credential roster grouped by class.

    ``entries`` items: ``real_name``, ``username``, ``password``,
    ``class_name``, ``role`` and optional ``is_homeroom``.
    """
    groups: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        class_name = str(entry.get("class_name") or "").strip()
        groups.setdefault(class_name, []).append(entry)

    for items in groups.values():
        items.sort(
            key=lambda e: (
                _ROLE_ORDER.get(str(e.get("role") or ""), 9),
                str(e.get("real_name") or ""),
            )
        )

    ordered_classes = sorted(name for name in groups if name)
    if "" in groups:
        ordered_classes.append("")

    blocks = []
    for class_name in ordered_classes:
        items = groups[class_name]
        heading = escape(class_name) if class_name else "未分班"
        blocks.append(
            '<div class="class-block">'
            f'<div class="class-title">{heading}（{len(items)} 人）</div>'
            f"{_class_table(items)}"
            "</div>"
        )

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    meta_bits = [f"共 {len(entries)} 人", f"打印时间 {stamp}"]
    if subtitle:
        meta_bits.insert(0, escape(subtitle))
    meta = " · ".join(meta_bits)

    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{escape(title)}</title><style>{_STYLE}</style></head><body>"
        f"<h1>{escape(title)}</h1><p class='meta'>{meta}</p>"
        f"{''.join(blocks)}"
        "</body></html>"
    )
