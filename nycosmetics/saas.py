"""
NYSaaS - Route cho Khu vực 2 (SaaS Dashboard) và Khu vực 4 (Platform Admin).
Đăng nhập độc lập bằng session platform_admin_id, không dùng chung phiên User cửa hàng.
"""
import re
import os
import uuid
import unicodedata

from datetime import datetime, timedelta
from functools import wraps
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from flask import Blueprint, render_template, request, redirect, url_for, flash, session, abort, current_app
from markupsafe import Markup
from sqlalchemy import or_, text, func
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash
from werkzeug.utils import secure_filename

from nycosmetics import db, dao
from nycosmetics.models import (
    AdminNYSaaS, TaiKhoanSaaS, CuaHang, GoiDichVu,
    DangKyDichVu, ThanhToan, CauHinhGiaoDien
)

# Khu vực 1: Trang chủ, đăng nhập, đăng ký và chọn gói dịch vụ
# Trang chủ và đăng nhập chung
public_bp = Blueprint(
    "public",
    __name__,
    template_folder="../templates"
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

def platform_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        admin_id = session.get("platform_admin_id")
        if not admin_id:
            return redirect(url_for("platform_admin.login", next=request.path))
        admin = db.session.get(AdminNYSaaS, admin_id)
        if not admin or admin.trang_thai != "ACTIVE":
            session.pop("platform_admin_id", None)
            return redirect(url_for("platform_admin.login"))
        return view(*args, **kwargs)
    return wrapped


def _audit(action, target_type, target_id=None, detail=None):
    """Lưu lịch sử vào bảng nhat_ky_he_thong (chạy SQL kèm theo gói)."""
    try:
        db.session.execute(text("""
            INSERT INTO nhat_ky_he_thong
                (admin_id, hanh_dong, doi_tuong, doi_tuong_id, chi_tiet, ip_address, created_at)
            VALUES
                (:admin_id, :action, :target_type, :target_id, :detail, :ip, NOW())
        """), {
            "admin_id": session.get("platform_admin_id"),
            "action": action, "target_type": target_type,
            "target_id": str(target_id) if target_id is not None else None,
            "detail": detail, "ip": request.headers.get("X-Forwarded-For", request.remote_addr)
        })
        db.session.commit()
    except Exception:
        db.session.rollback()
        # Không để lỗi ghi log làm hỏng thao tác quản trị chính.


def _parse_int(value):
    if value in (None, ""):
        return None
    return int(value)

# TRANG CHỦ NYSAAS
@public_bp.route("/")
def home():
    goi_dich_vus = dao.load_service_plans(active_only=True)
    pending_goi_id = session.pop("pending_goi_id", None)
    return render_template(
        "saas/nysaas/trang_chu_nysaas.html",
        goi_dich_vus=goi_dich_vus,
        pending_goi_id=pending_goi_id
    )

@public_bp.route("/login", methods=["GET", "POST"])
def login():
    error = None

    account_type = request.values.get("account_type", "SAAS")

    if account_type not in ("SAAS", "PLATFORM_ADMIN"):
        account_type = "SAAS"

    # Lưu gói khách hàng đã chọn trước khi đăng nhập
    goi_id = request.values.get("goi_id", type=int)

    if goi_id:
        session["pending_goi_id"] = goi_id

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        # =====================================
        # 1. ĐĂNG NHẬP TÀI KHOẢN NYSAAS
        # =====================================
        if account_type == "SAAS":

            account = TaiKhoanSaaS.query.filter_by(
                username=username
            ).first()

            if (
                account
                and account.trang_thai == "ACTIVE"
                and check_password_hash(account.password, password)
            ):
                # Xóa session SaaS cũ
                session.pop("saas_account_id", None)
                session.pop("saas_account_name", None)

                # Tạo session SaaS mới
                session["saas_account_id"] = account.id
                session["saas_account_name"] = account.ho_ten

                # Nếu khách hàng đã chọn gói trước khi đăng nhập
                pending_goi_id = session.get("pending_goi_id")

                if pending_goi_id:
                    # Chuyển sang route đăng ký gói của nysaas_bp
                    return redirect(
                        url_for(
                            "nysaas.tiep_tuc_dang_ky_goi"
                        )
                    )

                # Nếu không có gói đang chờ đăng ký
                return redirect(url_for("nysaas.dashboard"))

        # =====================================
        # 2. ĐĂNG NHẬP PLATFORM ADMIN
        # =====================================
        else:

            account = AdminNYSaaS.query.filter_by(
                username=username
            ).first()

            if (
                account
                and account.trang_thai == "ACTIVE"
                and check_password_hash(account.password, password)
            ):
                # Xóa session Admin cũ
                session.pop("platform_admin_id", None)
                session.pop("platform_admin_name", None)

                # Tạo session Admin mới
                session["platform_admin_id"] = account.id
                session["platform_admin_name"] = account.ho_ten

                # Chuyển đến Dashboard Platform Admin
                return redirect(
                    url_for("platform_admin.dashboard")
                )

        error = (
            "Tên đăng nhập hoặc mật khẩu không đúng, "
            "hoặc tài khoản đã bị khóa."
        )

    return render_template(
        "saas/nysaas/login.html",
        error=error,
        account_type=account_type
    )

@public_bp.route("/register", methods=["GET", "POST"])
def register():
    error = None
    if request.method == "POST":
        ho_ten = (request.form.get("ho_ten") or "").strip()
        username = (request.form.get("username") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        so_dien_thoai = (request.form.get("so_dien_thoai") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm") or ""

        if not ho_ten or not username or not email or not password:
            error = "Vui lòng nhập đầy đủ thông tin bắt buộc!"
        elif password != confirm:
            error = "Mật khẩu xác nhận không khớp!"
        else:
            acc = dao.create_saas_account(
                username=username,
                password=password,
                ho_ten=ho_ten,
                email=email,
                so_dien_thoai=so_dien_thoai,
                trang_thai="ACTIVE"
            )
            if not acc:
                error = "Tên đăng nhập hoặc Email đã tồn tại trong hệ thống!"
            else:
                flash("Đăng ký tài khoản NYSaaS thành công! Vui lòng đăng nhập.", "success")
                return redirect(url_for("public.login", account_type="SAAS"))

    return render_template("saas/nysaas/register.html", error=error)

@public_bp.route("/logout")
def logout():
    if session.get("platform_admin_id"):
        session.pop("platform_admin_id", None)
        session.pop("platform_admin_name", None)

    elif session.get("saas_account_id"):
        session.pop("saas_account_id", None)
        session.pop("saas_account_name", None)

        session.pop("pending_goi_id", None)
        session.pop("pending_dang_ky_id", None)
        session.pop("pending_subscription_id", None)

    flash("Bạn đã đăng xuất thành công.", "success")

    return redirect(url_for("public.home"))

# =============================
# TRANG KHÁCH HÀNG NYSAAS
def saas_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        account_id = session.get("saas_account_id")

        if not account_id:
            return redirect(
                url_for("public.login", account_type="SAAS")
            )

        account = db.session.get(TaiKhoanSaaS, account_id)

        if not account or account.trang_thai != "ACTIVE":
            session.pop("saas_account_id", None)
            session.pop("saas_account_name", None)

            return redirect(
                url_for("public.login", account_type="SAAS")
            )

        return view(*args, **kwargs)

    return wrapped

def xu_ly_dang_ky_goi(goi_id):
    saas_id = session.get("saas_account_id")

    # 1. Kiểm tra đăng nhập
    if not saas_id:
        session["pending_goi_id"] = goi_id
        return redirect(
            url_for(
                "public.login",
                account_type="SAAS",
                goi_id=goi_id
            )
        )

    # 2. Kiểm tra gói dịch vụ
    goi = GoiDichVu.query.filter_by(
        id=goi_id,
        trang_thai="ACTIVE"
    ).first()

    if not goi:
        abort(404)

    try:
        # 3. Tìm đăng ký đang chờ thanh toán của tài khoản
        dang_ky = DangKyDichVu.query.filter(
            DangKyDichVu.tai_khoan_saas_id == saas_id,
            DangKyDichVu.goi_dich_vu_id == goi.id,
            DangKyDichVu.trang_thai == "PENDING",
            DangKyDichVu.thanh_toans.any(
                ThanhToan.trang_thai == "PENDING"
            )
        ).order_by(
            DangKyDichVu.created_at.desc()
        ).first()

        # 4. Nếu chưa có đăng ký chờ thì tạo mới
        if not dang_ky:
            dang_ky = DangKyDichVu(
                tai_khoan_saas_id=saas_id,
                cua_hang_id=None,
                goi_dich_vu_id=goi.id,
                gia_tai_thoi_diem_dang_ky=goi.gia,
                thoi_han_ngay_tai_thoi_diem_dang_ky=goi.thoi_han_ngay,
                ngay_bat_dau=None,
                ngay_ket_thuc=None,
                trang_thai="PENDING"
            )

            db.session.add(dang_ky)
            db.session.flush()

        # 5. Kiểm tra thanh toán của đăng ký
        thanh_toan = ThanhToan.query.filter_by(
            dang_ky_id=dang_ky.id,
            trang_thai="PENDING"
        ).first()

        # 6. Nếu chưa có thanh toán chờ thì tạo mới
        if not thanh_toan:
            ma_giao_dich = (
                f"NYSAAS-G{goi.id}-U{saas_id}-"
                f"{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"
            )

            thanh_toan = ThanhToan(
                dang_ky_id=dang_ky.id,
                ma_giao_dich=ma_giao_dich,
                so_tien=dang_ky.gia_tai_thoi_diem_dang_ky,
                don_vi_tien_te="VND",
                phuong_thuc="PENDING",
                trang_thai="PENDING"
            )

            db.session.add(thanh_toan)

        db.session.commit()

        # 7. Lưu thông tin để mở trang thanh toán
        session["pending_subscription_id"] = dang_ky.id
        session.pop("pending_goi_id", None)

        return redirect(
            url_for(
                "nysaas.thanh_toan_goi",
                goi_id=goi.id
            )
        )

    except Exception:
        db.session.rollback()
        raise


@nysaas_bp.route(
    "/dang-ky-goi/<int:goi_id>",
    methods=["POST"]
)
@saas_required

def dang_ky_goi(goi_id):
    return xu_ly_dang_ky_goi(goi_id)

@nysaas_bp.route("/tiep-tuc-dang-ky-goi", methods=["GET"])
@saas_required

def tiep_tuc_dang_ky_goi():
    saas_id = session.get("saas_account_id")

    if not saas_id:
        return redirect(
            url_for("public.login", account_type="SAAS")
        )

    goi_id = session.get("pending_goi_id")

    if not goi_id:
        return redirect(url_for("nysaas.dashboard"))

    return xu_ly_dang_ky_goi(goi_id)

@nysaas_bp.route(
    "/thanh-toan-goi/<int:goi_id>",
    methods=["GET"]
)
@saas_required
def thanh_toan_goi(goi_id):
    saas_id = session.get("saas_account_id")
    dang_ky_id = session.get("pending_subscription_id")

    if not saas_id:
        return redirect(
            url_for("public.login", account_type="SAAS")
        )

    if not dang_ky_id:
        flash("Không tìm thấy thông tin đăng ký gói dịch vụ.", "warning")
        return redirect(url_for("public.index"))

    dang_ky = DangKyDichVu.query.filter_by(
        id=dang_ky_id,
        tai_khoan_saas_id=saas_id,
        goi_dich_vu_id=goi_id
    ).first()

    if not dang_ky:
        abort(404)

    if dang_ky.trang_thai != "PENDING":
        flash("Đăng ký này không còn ở trạng thái chờ thanh toán.", "warning")
        return redirect(url_for("nysaas.dashboard"))

    thanh_toan = ThanhToan.query.filter_by(
        dang_ky_id=dang_ky.id
    ).first()

    if not thanh_toan or thanh_toan.trang_thai != "PENDING":
        abort(404)

    goi = dang_ky.goi_dich_vu

    bank_id = "VCB"
    bank_account = "9869997080"
    momo_phone = "0869997080"
    account_holder = "NGUYEN THI NGOC NGOAN"

    so_tien = int(thanh_toan.so_tien)
    ma_giao_dich = thanh_toan.ma_giao_dich

    vietqr_url = (
        f"https://img.vietqr.io/image/"
        f"{bank_id}-{bank_account}-compact2.png"
        f"?amount={so_tien}"
        f"&addInfo={quote(ma_giao_dich)}"
        f"&accountName={quote(account_holder)}"
    )

    momo_qr_data = (
        f"2|99|{momo_phone}|{account_holder}||0|0|"
        f"{so_tien}|{ma_giao_dich}|transfer_myqr"
    )

    # Chỉ là ngày kết thúc dự kiến nếu được kích hoạt từ hôm nay.
    ngay_ket_thuc_du_kien = (
        datetime.utcnow() + timedelta(days=goi.thoi_han_ngay)
    )

    ngay_ket_thuc_str = (
        f"{ngay_ket_thuc_du_kien.day} tháng "
        f"{ngay_ket_thuc_du_kien.month}, "
        f"{ngay_ket_thuc_du_kien.year}"
    )

    return render_template(
        "saas/nysaas/payment.html",
        goi=goi,
        dang_ky=dang_ky,
        thanh_toan=thanh_toan,
        ngay_ket_thuc_str=ngay_ket_thuc_str,
        ma_giao_dich=ma_giao_dich,
        bank_id=bank_id,
        bank_account=bank_account,
        momo_phone=momo_phone,
        account_holder=account_holder,
        vietqr_url=vietqr_url,
        momo_qr_data=momo_qr_data
    )

@nysaas_bp.route(
    "/thanh-toan-goi/<int:goi_id>",
    methods=["POST"]
)
@saas_required
def xac_nhan_thanh_toan(goi_id):
    saas_id = session.get("saas_account_id")
    dang_ky_id = session.get("pending_subscription_id")

    if not saas_id:
        return redirect(
            url_for("public.login", account_type="SAAS")
        )

    dang_ky = DangKyDichVu.query.filter_by(
        id=dang_ky_id,
        tai_khoan_saas_id=saas_id,
        goi_dich_vu_id=goi_id
    ).first()

    if not dang_ky:
        abort(404)

    if dang_ky.trang_thai != "PENDING":
        flash("Đăng ký này không còn chờ thanh toán.", "warning")
        return redirect(url_for("nysaas.dashboard"))

    thanh_toan = ThanhToan.query.filter_by(
        dang_ky_id=dang_ky.id,
        trang_thai="PENDING"
    ).first()

    if not thanh_toan:
        abort(404)

    phuong_thuc = request.form.get("phuong_thuc")

    if phuong_thuc not in ("MOMO", "BANK_TRANSFER"):
        flash("Phương thức thanh toán không hợp lệ.", "danger")
        return redirect(
            url_for("nysaas.thanh_toan_goi", goi_id=goi_id)
        )

    thanh_toan.phuong_thuc = phuong_thuc
    db.session.commit()

    flash(
        "NYSaaS đã ghi nhận thông tin thanh toán của bạn. "
        "Gói dịch vụ đang chờ quản trị viên kiểm tra giao dịch.",
        "info"
    )

    return redirect(url_for("nysaas.dashboard"))

@nysaas_bp.route("/huy-thanh-toan/<int:dang_ky_id>", methods=["POST"])
@saas_required
def huy_thanh_toan(dang_ky_id):
    saas_id = session.get("saas_account_id")

    if not saas_id:
        return redirect(
            url_for("public.login", account_type="SAAS")
        )

    dang_ky = DangKyDichVu.query.filter_by(
        id=dang_ky_id,
        tai_khoan_saas_id=saas_id
    ).first_or_404()

    if dang_ky.trang_thai != "PENDING":
        flash("Không thể hủy thanh toán này.", "warning")
        return redirect(url_for("nysaas.dashboard"))

    dang_ky.trang_thai = "CANCELLED"

    thanh_toan = ThanhToan.query.filter_by(
        dang_ky_id=dang_ky.id,
        trang_thai="PENDING"
    ).first()

    if thanh_toan:
        thanh_toan.trang_thai = "FAILED"

    db.session.commit()

    session.pop("pending_subscription_id", None)

    flash("Đã hủy thanh toán gói dịch vụ.", "info")

    return redirect(url_for("public.home"))

@nysaas_bp.route("/dashboard")
@saas_required
def dashboard():

    # 1. Kiểm tra đăng nhập
    saas_id = session.get("saas_account_id")

    if not saas_id:
        return redirect(
            url_for("public.login", account_type="SAAS")
        )

    # 2. Lấy thông tin tài khoản
    tai_khoan = TaiKhoanSaaS.query.get(saas_id)

    if not tai_khoan:
        session.pop("saas_account_id", None)
        session.pop("saas_account_name", None)

        return redirect(
            url_for("public.login", account_type="SAAS")
        )

    # 3. Kiểm tra các đăng ký đã có kết quả nhưng chưa thông báo
    dang_ky_chua_thong_bao = DangKyDichVu.query.filter(
        DangKyDichVu.tai_khoan_saas_id == saas_id,
        DangKyDichVu.trang_thai.in_(["ACTIVE", "FAILED"]),
        DangKyDichVu.da_thong_bao_ket_qua == False
    ).all()

    for dang_ky in dang_ky_chua_thong_bao:

        ten_goi = dang_ky.goi_dich_vu.ten_goi

        if dang_ky.trang_thai == "ACTIVE":
            link_tao_cua_hang = url_for("nysaas.create_store")

            flash(
                Markup(
                    f"{ten_goi} của bạn đã được kích hoạt thành công. "
                    f'<a href="{link_tao_cua_hang}" '
                    f'class="alert-link fw-bold">'
                    "Hãy tạo cửa hàng của bạn ngay!"
                    "</a>"
                ),
                "success"
            )

        elif dang_ky.trang_thai == "FAILED":
            flash(
                f"Bạn chưa thanh toán gói {ten_goi}. "
                "Gói dịch vụ đã bị hủy.",
                "danger"
            )

        dang_ky.da_thong_bao_ket_qua = True

    # 4. Lấy danh sách cửa hàng thuộc tài khoản
    cua_hangs = CuaHang.query.filter_by(
        tai_khoan_saas_id=saas_id
    ).order_by(
        CuaHang.created_at.desc()
    ).all()

    total_stores = len(cua_hangs)

    active_stores = sum(
        1 for s in cua_hangs if s.trang_thai == "ACTIVE"
    )

    suspended_stores = sum(
        1 for s in cua_hangs if s.trang_thai == "SUSPENDED"
    )

    recent_stores = cua_hangs[:5]

    # 5. Lấy danh sách đăng ký dịch vụ
    dang_ky_list = DangKyDichVu.query.filter_by(
        tai_khoan_saas_id=saas_id
    ).order_by(
        DangKyDichVu.created_at.desc()
    ).all()

    total_subscriptions = len(dang_ky_list)

    active_subscriptions = [
        d for d in dang_ky_list
        if d.trang_thai == "ACTIVE"
    ]

    pending_subscriptions = sum(
        1 for d in dang_ky_list
        if d.trang_thai == "PENDING"
    )

    # 6. Kiểm tra gói sắp hết hạn
    now = datetime.utcnow()
    seven_days_later = now + timedelta(days=7)

    expiring = sum(
        1 for d in active_subscriptions
        if d.ngay_ket_thuc
        and now <= d.ngay_ket_thuc <= seven_days_later
    )

    # 7. Lấy gói dịch vụ đang hoạt động
    current_subscription = next(
        (
            d for d in active_subscriptions
            if not d.ngay_ket_thuc or d.ngay_ket_thuc >= now
        ),
        None
    )

    recent_subscriptions = dang_ky_list[:5]

    db.session.commit()
    return render_template(
        "saas/nysaas/dashboard_nysaas.html",

        tai_khoan=tai_khoan,
        now=now,

        total_stores=total_stores,
        active_stores=active_stores,
        suspended_stores=suspended_stores,
        recent_stores=recent_stores,

        total_subscriptions=total_subscriptions,
        active_subscriptions=len(active_subscriptions),
        pending_subscriptions=pending_subscriptions,
        expiring=expiring,
        current_subscription=current_subscription,
        recent_subscriptions=recent_subscriptions,
    )

# Chuyển tên cửa hàng thành slug - NYC Cosmetics → nyc-cosmetics

def tao_slug(ten):
    """Chuyển tên cửa hàng thành slug không dấu."""
    ten = unicodedata.normalize("NFD", ten)
    ten = "".join(
        c for c in ten
        if unicodedata.category(c) != "Mn"
    )
    ten = ten.lower().strip()
    ten = re.sub(r"[^a-z0-9]+", "-", ten)
    return ten.strip("-")


@nysaas_bp.route("/create-store", methods=["GET", "POST"])
@saas_required
def create_store():

    # 1. Kiểm tra đăng nhập
    saas_id = session.get("saas_account_id")

    if not saas_id:
        flash("Vui lòng đăng nhập tài khoản SaaS!", "warning")
        return redirect(url_for("public.login"))

    tai_khoan = db.session.get(TaiKhoanSaaS, saas_id)

    if not tai_khoan:
        session.pop("saas_account_id", None)
        flash("Tài khoản không tồn tại!", "danger")
        return redirect(url_for("public.login"))

    # 2. Kiểm tra gói dịch vụ còn hiệu lực và chưa được gắn cửa hàng
    now = datetime.utcnow()

    dang_ky = DangKyDichVu.query.filter(
        DangKyDichVu.tai_khoan_saas_id == saas_id,
        DangKyDichVu.trang_thai == "ACTIVE",
        DangKyDichVu.ngay_bat_dau <= now,
        DangKyDichVu.ngay_ket_thuc > now,
        DangKyDichVu.cua_hang_id.is_(None)
    ).order_by(
        DangKyDichVu.ngay_bat_dau.desc()
    ).first()

    if not dang_ky:
        flash(
            "Bạn chưa có gói dịch vụ ACTIVE phù hợp để tạo cửa hàng!",
            "warning"
        )
        return redirect(url_for("nysaas.dashboard"))

    if request.method == "GET":
        return render_template(
            "saas/nysaas/create_store.html",
            tai_khoan=tai_khoan,
            dang_ky=dang_ky
        )

    # 3. Lấy thông tin từ form
    ten_cua_hang = request.form.get(
        "ten_cua_hang", ""
    ).strip()

    slug = request.form.get("slug", "").strip().lower()

    email = request.form.get("email", "").strip()
    so_dien_thoai = request.form.get(
        "so_dien_thoai", ""
    ).strip()

    dia_chi = request.form.get("dia_chi", "").strip()

    ten_thuong_hieu = request.form.get(
        "ten_thuong_hieu", ""
    ).strip() or ten_cua_hang

    mau_chu_dao = request.form.get(
        "mau_chu_dao", "#2E7D32"
    ).strip()

    mau_phu = request.form.get(
        "mau_phu", "#FFFFFF"
    ).strip()

    font_chu = request.form.get(
        "font_chu", "Roboto"
    ).strip()

    mo_ta = request.form.get("mo_ta", "").strip()

    # 4. Kiểm tra dữ liệu
    if not ten_cua_hang:
        flash("Vui lòng nhập tên cửa hàng!", "danger")
        return render_template(
            "saas/nysaas/create_store.html",
            tai_khoan=tai_khoan,
            dang_ky=dang_ky
        )

    if not slug:
        slug = tao_slug(ten_cua_hang)

    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        flash(
            "Đường dẫn chỉ được chứa chữ thường, số và dấu gạch ngang!",
            "danger"
        )
        return render_template(
            "saas/nysaas/create_store.html",
            tai_khoan=tai_khoan,
            dang_ky=dang_ky
        )

    if CuaHang.query.filter_by(slug=slug).first():
        flash("Đường dẫn cửa hàng đã được sử dụng!", "danger")
        return render_template(
            "saas/nysaas/create_store.html",
            tai_khoan=tai_khoan,
            dang_ky=dang_ky
        )

    if not re.fullmatch(r"0[0-9]{9}", so_dien_thoai):
        flash(
            "Số điện thoại phải có đúng 10 chữ số và bắt đầu bằng 0!",
            "danger"
        )
        return render_template(
            "saas/nysaas/create_store.html",
            tai_khoan=tai_khoan,
            dang_ky=dang_ky
        )

    if not re.fullmatch(r"#[0-9a-fA-F]{6}", mau_chu_dao):
        flash("Màu chủ đạo không hợp lệ!", "danger")
        return render_template(
            "saas/nysaas/create_store.html",
            tai_khoan=tai_khoan,
            dang_ky=dang_ky
        )

    if not re.fullmatch(r"#[0-9a-fA-F]{6}", mau_phu):
        flash("Màu phụ không hợp lệ!", "danger")
        return render_template(
            "saas/nysaas/create_store.html",
            tai_khoan=tai_khoan,
            dang_ky=dang_ky
        )

    # 5. Kiểm tra và lưu hình ảnh
    upload_folder = os.path.join(
        current_app.root_path,
        "static",
        "uploads",
        "stores",
        slug
    )

    allowed_images = {
        "logo": {"png", "jpg", "jpeg", "webp"},
        "favicon": {"png", "jpg", "jpeg", "webp", "ico"},
        "banner": {"png", "jpg", "jpeg", "webp"}
    }

    files = {
        "logo": request.files.get("logo"),
        "favicon": request.files.get("favicon"),
        "banner": request.files.get("banner")
    }

    # Kiểm tra phần mở rộng trước khi lưu bất kỳ file nào
    for field, file in files.items():
        if file and file.filename:
            filename = secure_filename(file.filename)

            if (
                "." not in filename
                or filename.rsplit(".", 1)[1].lower()
                not in allowed_images[field]
            ):
                flash(
                    f"File {field} không đúng định dạng ảnh cho phép!",
                    "danger"
                )
                return render_template(
                    "saas/nysaas/create_store.html",
                    tai_khoan=tai_khoan,
                    dang_ky=dang_ky
                )

    saved_files = []

    def save_image(file, field):
        if not file or not file.filename:
            return None

        original_name = secure_filename(file.filename)
        extension = original_name.rsplit(".", 1)[1].lower()

        # Tạo tên file ngẫu nhiên để tránh trùng tên
        new_filename = f"{field}_{uuid.uuid4().hex}.{extension}"

        os.makedirs(upload_folder, exist_ok=True)

        file_path = os.path.join(
            upload_folder,
            new_filename
        )

        file.save(file_path)
        saved_files.append(file_path)

        # Lưu đường dẫn tương đối vào database
        return f"uploads/stores/{slug}/{new_filename}"

    try:
        logo_path = save_image(files["logo"], "logo")
        favicon_path = save_image(files["favicon"], "favicon")
        banner_path = save_image(files["banner"], "banner")

        # 6. Tạo cửa hàng
        cua_hang = CuaHang(
            tai_khoan_saas_id=saas_id,
            ten_cua_hang=ten_cua_hang,
            slug=slug,
            email=email,
            so_dien_thoai=so_dien_thoai,
            dia_chi=dia_chi or None,
            trang_thai="ACTIVE"
        )

        db.session.add(cua_hang)
        db.session.flush()

        # 7. Tạo cấu hình giao diện
        cau_hinh = CauHinhGiaoDien(
            cua_hang_id=cua_hang.id,
            ten_thuong_hieu=ten_thuong_hieu,
            logo=logo_path,
            favicon=favicon_path,
            mau_chu_dao=mau_chu_dao,
            mau_phu=mau_phu,
            font_chu=font_chu,
            banner=banner_path,
            mo_ta=mo_ta or None
        )

        db.session.add(cau_hinh)

        # 8. Gắn gói dịch vụ với cửa hàng
        dang_ky.cua_hang_id = cua_hang.id

        # 9. Lưu tất cả trong cùng transaction
        db.session.commit()

        flash(
            "Tạo cửa hàng và cấu hình giao diện thành công!",
            "success"
        )

        return redirect(
            url_for("nysaas.quan_ly_cua_hang")
        )

    except IntegrityError:
        db.session.rollback()

        for path in saved_files:
            if os.path.exists(path):
                os.remove(path)

        current_app.logger.exception(
            "Lỗi dữ liệu khi tạo cửa hàng"
        )

        flash(
            "Không thể tạo cửa hàng. Slug hoặc dữ liệu có thể đã bị trùng!",
            "danger"
        )

    except Exception:
        db.session.rollback()

        for path in saved_files:
            if os.path.exists(path):
                os.remove(path)

        current_app.logger.exception(
            "Lỗi khi tạo cửa hàng"
        )

        flash(
            "Đã xảy ra lỗi khi tạo cửa hàng. Vui lòng thử lại!",
            "danger"
        )

    return render_template(
        "saas/nysaas/create_store.html",
        tai_khoan=tai_khoan,
        dang_ky=dang_ky
    )

@nysaas_bp.route("/store-management")
@saas_required
def quan_ly_cua_hang():
    keyword = (request.args.get("q") or "").strip()
    page = request.args.get("page", 1, type=int)

    now = datetime.utcnow()

    # Tìm đăng ký ACTIVE mới nhất của từng cửa hàng
    latest_subscription = (
        db.session.query(
            DangKyDichVu.cua_hang_id.label("store_id"),
            func.max(DangKyDichVu.id).label("subscription_id")
        )
        .filter(
            DangKyDichVu.cua_hang_id.isnot(None),
            DangKyDichVu.trang_thai == "ACTIVE",
            DangKyDichVu.ngay_bat_dau <= now,
            DangKyDichVu.ngay_ket_thuc > now
        )
        .group_by(DangKyDichVu.cua_hang_id)
        .subquery()
    )

    # Lấy cửa hàng có gói dịch vụ còn hiệu lực
    query = (
        db.session.query(CuaHang, DangKyDichVu)
        .join(
            latest_subscription,
            CuaHang.id == latest_subscription.c.store_id
        )
        .join(
            DangKyDichVu,
            DangKyDichVu.id == latest_subscription.c.subscription_id
        )
        .join(
            TaiKhoanSaaS,
            CuaHang.tai_khoan_saas_id == TaiKhoanSaaS.id
        )
        .join(
            GoiDichVu,
            DangKyDichVu.goi_dich_vu_id == GoiDichVu.id
        )
    )

    # Tìm kiếm theo tên cửa hàng
    if keyword:
        query = query.filter(
            CuaHang.ten_cua_hang.ilike(f"%{keyword}%")
        )

    # Sắp xếp cửa hàng mới nhất trước
    query = query.order_by(CuaHang.created_at.desc())

    # Phân trang: 10 cửa hàng / trang
    pagination = query.paginate(
        page=page,
        per_page=10,
        error_out=False
    )

    rows = pagination.items

    return render_template(
        "saas/nysaas/store_management.html",
        rows=rows,
        pagination=pagination,
        q=keyword
    )

@nysaas_bp.route(
    "/store-management/<int:store_id>/create-admin",
    methods=["GET", "POST"]
)
@saas_required
def tao_admin_cua_hang(store_id):

    # Lấy ID tài khoản SaaS đang đăng nhập
    saas_id = session.get("saas_account_id")

    # Chỉ được tạo Admin cho cửa hàng thuộc tài khoản SaaS hiện tại
    cua_hang = CuaHang.query.filter_by(
        id=store_id,
        tai_khoan_saas_id=saas_id
    ).first_or_404()

    if request.method == "POST":

        name = (request.form.get("name") or "").strip()
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""
        email = (request.form.get("email") or "").strip()
        dien_thoai = (request.form.get("dienThoai") or "").strip()

        # Kiểm tra dữ liệu
        if not all([name, username, password, email, dien_thoai]):
            flash("Vui lòng nhập đầy đủ thông tin!", "danger")

        elif len(password) < 8:
            flash("Mật khẩu phải có ít nhất 8 ký tự!", "danger")

        elif password != confirm_password:
            flash("Mật khẩu xác nhận không khớp!", "danger")

        elif not dien_thoai.isdigit() or len(dien_thoai) != 10 or not dien_thoai.startswith("0"):
            flash("Số điện thoại phải gồm 10 chữ số và bắt đầu bằng số 0!", "danger")

        else:
            # Sinh mã Admin
            ma_admin = dao.generate_admin_code(cua_hang.id)

            # Tạo tài khoản Admin cho cửa hàng
            success, message = dao.add_admin(
                name=name,
                username=username,
                password=password,
                email=email,
                dienThoai=dien_thoai,
                maAdmin=ma_admin,
                cua_hang_id=cua_hang.id
            )

            if success:
                flash(
                    f"Đã tạo tài khoản Admin cho cửa hàng {cua_hang.ten_cua_hang}!",
                    "success"
                )

                return redirect(
                    url_for("nysaas.quan_ly_cua_hang")
                )

            flash(message, "danger")

    return render_template(
        "saas/nysaas/create_store_admin_account.html",
        cua_hang=cua_hang
    )

@nysaas_bp.route("/registration-history")
@saas_required
def lich_su_dang_ky():
    return render_template(
        "saas/nysaas/registration_history.html"
    )




#=============================================
# ADMIN NYSAAS

@platform_admin_bp.route("/")
@platform_required
def dashboard():
    now = datetime.utcnow()
    soon = now + timedelta(days=7)
    total_accounts = TaiKhoanSaaS.query.count()
    total_stores = CuaHang.query.count()
    active_stores = CuaHang.query.filter_by(trang_thai="ACTIVE").count()
    suspended_stores = CuaHang.query.filter_by(trang_thai="SUSPENDED").count()
    expiring = DangKyDichVu.query.filter(
        DangKyDichVu.trang_thai == "ACTIVE",
        DangKyDichVu.ngay_ket_thuc >= now,
        DangKyDichVu.ngay_ket_thuc <= soon
    ).count()
    expired = DangKyDichVu.query.filter(
        or_(DangKyDichVu.trang_thai == "EXPIRED",
            (DangKyDichVu.trang_thai == "ACTIVE") & (DangKyDichVu.ngay_ket_thuc < now))
    ).count()
    recent_stores = CuaHang.query.order_by(CuaHang.created_at.desc()).limit(8).all()
    recent_payments = ThanhToan.query.order_by(ThanhToan.created_at.desc()).limit(8).all()

    # ĐẾM SỐ GIAO DỊCH ĐANG CHỜ XỬ LÝ
    pending_payments = (
        ThanhToan.query
        .filter(
            ThanhToan.trang_thai == "PENDING"
        )
        .count()
    )

    return render_template("saas/platform_admin/dashboard_admin_nysaas.html",
        total_accounts=total_accounts,
        total_stores=total_stores,
        active_stores=active_stores,
        suspended_stores=suspended_stores,
        expiring=expiring, expired=expired,
        recent_stores=recent_stores,
        recent_payments=recent_payments,
        pending_payments=pending_payments
    )


@platform_admin_bp.route("/admin-payment-management")
def quan_ly_thanh_toan():
    if not session.get("platform_admin_id"):
        return redirect(
            url_for(
                "public.login",
                account_type="PLATFORM_ADMIN"
            )
        )

    # LẤY THÔNG TIN TÌM KIẾM VÀ LỌC
    current_page = request.args.get(
        "page", 1, type=int
    )

    kw = request.args.get(
        "kw", ""
    ).strip()

    trang_thai = request.args.get(
        "trang_thai", ""
    ).strip().upper()

    current_page = max(current_page, 1)

    if trang_thai not in ["PENDING", "SUCCESS", "FAILED"]:
        trang_thai = ""

    query = (
        ThanhToan.query
        .join(
            DangKyDichVu,
            ThanhToan.dang_ky_id == DangKyDichVu.id
        )
        .join(
            TaiKhoanSaaS,
            DangKyDichVu.tai_khoan_saas_id == TaiKhoanSaaS.id
        )
    )

    if kw:
        tu_khoa = f"%{kw}%"

        query = query.filter(
            or_(
                ThanhToan.ma_giao_dich.ilike(tu_khoa),
                TaiKhoanSaaS.so_dien_thoai.ilike(tu_khoa)
            )
        )

    if trang_thai:
        query = query.filter(
            ThanhToan.trang_thai == trang_thai
        )

    total_payments = query.count()

    # PHÂN TRANG
    per_page = 8

    total_pages = (
        (total_payments + per_page - 1) // per_page
    )

    if total_pages > 0 and current_page > total_pages:
        current_page = total_pages

    thanh_toans = (
        query
        .order_by(ThanhToan.created_at.desc())
        .offset((current_page - 1) * per_page)
        .limit(per_page)
        .all()
    )

    # ĐẾM SỐ GIAO DỊCH ĐANG CHỜ XỬ LÝ
    pending_payments = (
        ThanhToan.query
        .filter(
            ThanhToan.trang_thai == "PENDING"
        )
        .count()
    )

    return render_template(
        "saas/platform_admin/admin_payment_management.html",
        thanh_toans=thanh_toans,
        current_page=current_page,
        total_pages=total_pages,
        total_payments=total_payments,
        kw=kw,
        trang_thai=trang_thai,
        pending_payments=pending_payments
    )

@platform_admin_bp.route(
    "/admin-payment-management/<int:thanh_toan_id>/cap-nhat",
    methods=["POST"]
)
def cap_nhat_trang_thai_thanh_toan(thanh_toan_id):

    # 1. Kiểm tra quyền Admin
    if not session.get("platform_admin_id"):
        return redirect(
            url_for("public.login", account_type="PLATFORM_ADMIN")
        )

    # 2. Lấy giao dịch
    thanh_toan = ThanhToan.query.filter_by(
        id=thanh_toan_id
    ).with_for_update().first_or_404()

    dang_ky = DangKyDichVu.query.filter_by(
        id=thanh_toan.dang_ky_id
    ).with_for_update().first_or_404()

    # 3. Chỉ cho phép xử lý giao dịch PENDING
    if thanh_toan.trang_thai != "PENDING":
        flash(
            "Giao dịch đã được xử lý, không thể thay đổi trạng thái.",
            "warning"
        )
        return redirect(url_for("platform_admin.quan_ly_thanh_toan"))

    # 4. Kiểm tra đăng ký dịch vụ
    if dang_ky.trang_thai != "PENDING":
        flash(
            "Đăng ký dịch vụ không còn ở trạng thái chờ xử lý.",
            "warning"
        )
        return redirect(url_for("platform_admin.quan_ly_thanh_toan"))

    # 5. Lấy trạng thái mới từ form
    trang_thai_moi = request.form.get("trang_thai")

    if trang_thai_moi not in ["SUCCESS", "FAILED"]:
        flash("Trạng thái thanh toán không hợp lệ.", "danger")
        return redirect(url_for("platform_admin.quan_ly_thanh_toan"))

    now = datetime.utcnow()

    try:

        # TRƯỜNG HỢP 1: THANH TOÁN THÀNH CÔNG
        if trang_thai_moi == "SUCCESS":

            thanh_toan.trang_thai = "SUCCESS"
            thanh_toan.ngay_thanh_toan = now

            dang_ky.trang_thai = "ACTIVE"
            dang_ky.ngay_bat_dau = now

            # Sử dụng thời hạn đã lưu tại thời điểm đăng ký
            dang_ky.ngay_ket_thuc = now + timedelta(
                days=dang_ky.thoi_han_ngay_tai_thoi_diem_dang_ky
            )

            dang_ky.da_thong_bao_ket_qua = False

            flash(
                "Xác nhận thanh toán thành công. "
                "Gói dịch vụ đã được kích hoạt.",
                "success"
            )

        # TRƯỜNG HỢP 2: THANH TOÁN THẤT BẠI
        elif trang_thai_moi == "FAILED":

            thanh_toan.trang_thai = "FAILED"

            dang_ky.trang_thai = "FAILED"
            dang_ky.da_thong_bao_ket_qua = False

        db.session.commit()

    except Exception:
        db.session.rollback()
        raise

    return redirect(url_for("platform_admin.quan_ly_thanh_toan"))

@platform_admin_bp.route("/accounts")
@platform_required
def accounts():
    keyword = (request.args.get("q") or "").strip()
    status = request.args.get("status") or ""
    query = TaiKhoanSaaS.query
    if keyword:
        like = f"%{keyword}%"
        query = query.filter(or_(TaiKhoanSaaS.username.ilike(like),
            TaiKhoanSaaS.ho_ten.ilike(like), TaiKhoanSaaS.email.ilike(like)))
    if status:
        query = query.filter(TaiKhoanSaaS.trang_thai == status)
    rows = query.order_by(TaiKhoanSaaS.created_at.desc()).all()
    return render_template("saas/platform_admin/accounts.html", rows=rows, q=keyword, status=status)


@platform_admin_bp.route("/accounts/<int:account_id>", methods=["GET", "POST"])
@platform_required
def account_detail(account_id):
    account = db.session.get(TaiKhoanSaaS, account_id) or abort(404)
    if request.method == "POST":
        new_status = request.form.get("trang_thai")
        if new_status not in {"ACTIVE", "LOCKED", "PENDING"}:
            abort(400)
        old = account.trang_thai
        account.trang_thai = new_status
        db.session.commit()
        _audit("UPDATE_STATUS", "TaiKhoanSaaS", account.id, f"{old} -> {new_status}")
        flash("Đã cập nhật trạng thái tài khoản SaaS.", "success")
        return redirect(url_for("platform_admin.account_detail", account_id=account.id))
    stores = CuaHang.query.filter_by(tai_khoan_saas_id=account.id).order_by(CuaHang.created_at.desc()).all()
    return render_template("saas/platform_admin/account_detail.html", account=account, stores=stores)


@platform_admin_bp.route("/stores")
@platform_required
def stores():
    keyword = (request.args.get("q") or "").strip()
    status = request.args.get("status") or ""
    query = CuaHang.query.join(TaiKhoanSaaS, CuaHang.tai_khoan_saas_id == TaiKhoanSaaS.id)
    if keyword:
        like = f"%{keyword}%"
        query = query.filter(or_(CuaHang.ten_cua_hang.ilike(like),
            CuaHang.slug.ilike(like), TaiKhoanSaaS.ho_ten.ilike(like),
            TaiKhoanSaaS.email.ilike(like)))
    if status:
        query = query.filter(CuaHang.trang_thai == status)
    rows = query.order_by(CuaHang.created_at.desc()).all()
    now = datetime.utcnow()
    return render_template("saas/platform_admin/stores.html", rows=rows, q=keyword, status=status, now=now)


@platform_admin_bp.route("/stores/<int:store_id>/status", methods=["POST"])
@platform_required
def store_status(store_id):
    store = db.session.get(CuaHang, store_id) or abort(404)
    new_status = request.form.get("trang_thai")
    if new_status not in {"PENDING", "ACTIVE", "READ_ONLY", "SUSPENDED", "CLOSED"}:
        abort(400)
    old = store.trang_thai
    store.trang_thai = new_status
    db.session.commit()
    _audit("UPDATE_STATUS", "CuaHang", store.id, f"{old} -> {new_status}")
    flash(f"Đã chuyển cửa hàng sang trạng thái {new_status}.", "success")
    return redirect(url_for("platform_admin.stores"))


@platform_admin_bp.route("/plans", methods=["GET", "POST"])
@platform_required
def plans():
    if request.method == "POST":
        try:
            name = (request.form.get("ten_goi") or "").strip()
            price = Decimal(request.form.get("gia") or "0")
            days = int(request.form.get("thoi_han_ngay") or "0")
            if not name or price < 0 or days <= 0:
                raise ValueError("Vui lòng nhập tên gói, giá không âm và thời hạn lớn hơn 0.")
            plan = GoiDichVu(ten_goi=name, mo_ta=request.form.get("mo_ta"),
                gia=price, thoi_han_ngay=days,
                gioi_han_nhan_vien=_parse_int(request.form.get("gioi_han_nhan_vien")),
                gioi_han_san_pham=_parse_int(request.form.get("gioi_han_san_pham")),
                gioi_han_cua_hang=_parse_int(request.form.get("gioi_han_cua_hang")),
                trang_thai=request.form.get("trang_thai", "ACTIVE"))
            db.session.add(plan)
            db.session.commit()
            _audit("CREATE", "GoiDichVu", plan.id, f"Tạo gói {name}")
            flash("Đã tạo gói dịch vụ.", "success")
        except (ValueError, InvalidOperation) as exc:
            db.session.rollback()
            flash(str(exc), "danger")
        except Exception:
            db.session.rollback()
            flash("Không thể tạo gói. Kiểm tra tên gói có bị trùng không.", "danger")
        return redirect(url_for("platform_admin.plans"))
    rows = GoiDichVu.query.order_by(GoiDichVu.gia.asc()).all()
    return render_template("saas/platform_admin/plans.html", rows=rows)


@platform_admin_bp.route("/plans/<int:plan_id>/update", methods=["POST"])
@platform_required
def update_plan(plan_id):
    plan = db.session.get(GoiDichVu, plan_id) or abort(404)
    try:
        plan.ten_goi = (request.form.get("ten_goi") or "").strip()
        plan.mo_ta = request.form.get("mo_ta")
        plan.gia = Decimal(request.form.get("gia") or "0")
        plan.thoi_han_ngay = int(request.form.get("thoi_han_ngay") or "0")
        plan.gioi_han_nhan_vien = _parse_int(request.form.get("gioi_han_nhan_vien"))
        plan.gioi_han_san_pham = _parse_int(request.form.get("gioi_han_san_pham"))
        plan.gioi_han_cua_hang = _parse_int(request.form.get("gioi_han_cua_hang"))
        plan.trang_thai = request.form.get("trang_thai", "ACTIVE")
        if not plan.ten_goi or plan.gia < 0 or plan.thoi_han_ngay <= 0:
            raise ValueError("Dữ liệu gói dịch vụ không hợp lệ.")
        db.session.commit()
        _audit("UPDATE", "GoiDichVu", plan.id, "Cập nhật thông tin gói")
        flash("Đã cập nhật gói dịch vụ.", "success")
    except Exception as exc:
        db.session.rollback()
        flash(str(exc) or "Không thể cập nhật gói.", "danger")
    return redirect(url_for("platform_admin.plans"))


@platform_admin_bp.route("/subscriptions")
@platform_required
def subscriptions():
    status = request.args.get("status") or ""
    query = DangKyDichVu.query
    if status:
        query = query.filter(DangKyDichVu.trang_thai == status)
    rows = query.order_by(DangKyDichVu.created_at.desc()).all()
    now = datetime.utcnow()
    return render_template("saas/platform_admin/subscriptions.html", rows=rows, status=status, now=now)

@platform_admin_bp.route("/activity")
@platform_required
def activity():
    # Nhật ký lưu trong MySQL; yêu cầu chạy create_platform_audit.sql trước.
    try:
        rows = db.session.execute(text("""
            SELECT id, admin_id, hanh_dong, doi_tuong, doi_tuong_id,
                   chi_tiet, ip_address, created_at
            FROM nhat_ky_he_thong ORDER BY created_at DESC LIMIT 300
        """)).mappings().all()
        warning = None
    except Exception:
        db.session.rollback()
        rows, warning = [], "Chưa có bảng nhật ký. Hãy chạy create_platform_audit.sql trong MySQL."
    return render_template("saas/platform_admin/activity.html", rows=rows, warning=warning)


# Lưu ý:
# - nysaas_bp dành cho các route của chủ tài khoản SaaS (Khu vực 2).
# - platform_admin_bp chứa các route Platform Admin (Khu vực 4) ở phía trên.
# - Hai Blueprint dùng session key riêng; không dùng chung Flask-Login của User cửa hàng.
