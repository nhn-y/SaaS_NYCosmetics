"""
NYSaaS - Route cho Khu vực 2 (SaaS Dashboard) và Khu vực 4 (Platform Admin).
Đăng nhập độc lập bằng session platform_admin_id, không dùng chung phiên User cửa hàng.
"""
from datetime import datetime, timedelta
from functools import wraps
from decimal import Decimal, InvalidOperation

from flask import Blueprint, render_template, request, redirect, url_for, flash, session, abort
from sqlalchemy import or_, text
from werkzeug.security import check_password_hash

from nycosmetics import db
from nycosmetics.models import (
    AdminNYSaaS, TaiKhoanSaaS, CuaHang, GoiDichVu,
    DangKyDichVu, ThanhToan
)

# Khu vực 2: SaaS Dashboard (các route SaaS sẽ được bổ sung trong cùng file này).
# saas.py nằm trong package nycosmetics/, còn templates/ nằm ở thư mục gốc project.
nysaas_bp = Blueprint(
    "nysaas",
    __name__,
    url_prefix="/nysaas",
    template_folder="../templates"
)

# Khu vực 4: Platform Admin.
platform_admin_bp = Blueprint(
    "platform_admin",
    __name__,
    url_prefix="/platform-admin",
    template_folder="../templates"
)

# Lưu ý:
# - nysaas_bp dành cho các route của chủ tài khoản SaaS (Khu vực 2).
# - platform_admin_bp chứa các route Platform Admin (Khu vực 4) ở phía trên.
# - Hai Blueprint dùng session key riêng; không dùng chung Flask-Login của User cửa hàng.
