"""Citable evidence reports for a single case."""

from app.modules.reports.render import render_report_html
from app.modules.reports.service import build_report

__all__ = ["build_report", "render_report_html"]
