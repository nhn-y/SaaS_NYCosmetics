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

from nycosmetics import db, dao
from nycosmetics.models import (
    AdminNYSaaS, TaiKhoanSaaS, CuaHang, GoiDichVu,
    DangKyDichVu, ThanhToan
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
# @public_bp.route("/")
# def home():
#     return render_template(
#         "saas/nysaas/trang_chu_nysaas.html"
#     )
#
# @public_bp.route("/login", methods=["GET", "POST"])
# def login():
#     error = None
#
#     account_type = request.values.get(
#         "account_type", "SAAS"
#     )
#
#     if account_type not in ("SAAS", "PLATFORM_ADMIN"):
#         account_type = "SAAS"
#
#     if request.method == "POST":
#         username = (request.form.get("username") or "").strip()
#         password = request.form.get("password") or ""
#
#         if account_type == "SAAS":
#             account = TaiKhoanSaaS.query.filter_by(
#                 username=username
#             ).first()
#
#             if (
#                 account
#                 and account.trang_thai == "ACTIVE"
#                 and check_password_hash(account.password, password)
#             ):
#                 # Chỉ lưu phiên của tài khoản SaaS
#                 session.pop("saas_account_id", None)
#                 session.pop("saas_account_name", None)
#
#                 session["saas_account_id"] = account.id
#                 session["saas_account_name"] = account.ho_ten
#
#                 return redirect(url_for("nysaas.dashboard"))
#
#         else:
#             account = AdminNYSaaS.query.filter_by(
#                 username=username
#             ).first()
#
#             if (
#                 account
#                 and account.trang_thai == "ACTIVE"
#                 and check_password_hash(account.password, password)
#             ):
#                 # Chỉ lưu phiên của Platform Admin
#                 session.pop("platform_admin_id", None)
#                 session.pop("platform_admin_name", None)
#
#                 session["platform_admin_id"] = account.id
#                 session["platform_admin_name"] = account.ho_ten
#
#                 return redirect(
#                     url_for("platform_admin.dashboard_admin_nysaas")
#                 )
#
#         error = "Tên đăng nhập hoặc mật khẩu không đúng, hoặc tài khoản đã bị khóa."
#
#     return render_template(
#         "saas/nysaas/login.html",
#         error=error,
#         account_type=account_type
#     )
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

    goi_id = request.args.get("goi_id", type=int)
    if goi_id:
        session["pending_goi_id"] = goi_id

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if account_type == "SAAS":
            account = TaiKhoanSaaS.query.filter_by(username=username).first()

            if (
                account
                and account.trang_thai == "ACTIVE"
                and check_password_hash(account.password, password)
            ):
                session.pop("saas_account_id", None)
                session.pop("saas_account_name", None)

                session["saas_account_id"] = account.id
                session["saas_account_name"] = account.ho_ten

                if session.get("pending_goi_id"):
                    return redirect(url_for("public.home"))

                return redirect(url_for("nysaas.dashboard"))

        else:
            account = AdminNYSaaS.query.filter_by(username=username).first()

            if (
                account
                and account.trang_thai == "ACTIVE"
                and check_password_hash(account.password, password)
            ):
                session.pop("platform_admin_id", None)
                session.pop("platform_admin_name", None)

                session["platform_admin_id"] = account.id
                session["platform_admin_name"] = account.ho_ten

                return redirect(url_for("platform_admin.dashboard"))

        error = "Tên đăng nhập hoặc mật khẩu không đúng, hoặc tài khoản đã bị khóa."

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
    session.pop("saas_account_id", None)
    session.pop("saas_account_name", None)
    session.pop("pending_goi_id", None)
    session.pop("pending_dang_ky_id", None)
    return redirect(url_for("public.home"))

# @public_bp.route("/dang-ky-goi/<int:goi_id>", methods=["POST"])
# def dang_ky_goi(goi_id):
#     saas_id = session.get("saas_account_id")
#     if not saas_id:
#         session["pending_goi_id"] = goi_id
#         return redirect(url_for("public.login", account_type="SAAS", goi_id=goi_id))
#
#     goi = dao.get_service_plan(goi_id, active_only=True)
#     if not goi:
#         abort(404)
#
#     session["selected_plan_id"] = goi.id
#     flash(f"Bạn đã xác nhận chọn gói '{goi.ten_goi}'. Hãy thiết lập thông tin cửa hàng để kích hoạt!", "success")
#     return redirect(url_for("nysaas.dashboard"))

@public_bp.route("/dang-ky-goi/<int:goi_id>", methods=["POST"])
def dang_ky_goi(goi_id):
    saas_id = session.get("saas_account_id")
    if not saas_id:
        session["pending_goi_id"] = goi_id
        return redirect(url_for("public.login", account_type="SAAS", goi_id=goi_id))

    goi = dao.get_service_plan(goi_id, active_only=True)
    if not goi:
        abort(404)

    session["selected_plan_id"] = goi.id
    session["subscription_status"] = "PENDING"
    return redirect(url_for("public.thanh_toan_goi", goi_id=goi.id))


@public_bp.route("/thanh-toan-goi/<int:goi_id>", methods=["GET"])
def thanh_toan_goi(goi_id):
    saas_id = session.get("saas_account_id")
    if not saas_id:
        session["pending_goi_id"] = goi_id
        return redirect(url_for("public.login", account_type="SAAS", goi_id=goi_id))

    goi = dao.get_service_plan(goi_id, active_only=True)
    if not goi:
        abort(404)

    bank_id = "VCB"
    bank_account = "9869997080"
    momo_phone = "0869997080"
    account_holder = "NGUYEN THI NGOC NGOAN"

    so_tien = int(goi.gia)
    ma_giao_dich = f"NYSAAS G{goi.id} U{saas_id} {datetime.now().strftime('%H%M%S')}"

    vietqr_url = (
        f"https://img.vietqr.io/image/{bank_id}-{bank_account}-compact2.png"
        f"?amount={so_tien}&addInfo={ma_giao_dich}&accountName={account_holder}"
    )
    momo_qr_data = f"2|99|{momo_phone}|{account_holder}||0|0|{so_tien}|{ma_giao_dich}|transfer_myqr"

    ngay_ket_thuc = datetime.now() + timedelta(days=goi.thoi_han_ngay)
    ngay_ket_thuc_str = f"{ngay_ket_thuc.day} tháng {ngay_ket_thuc.month}, {ngay_ket_thuc.year}"

    return render_template(
        "saas/nysaas/payment.html",
        goi=goi,
        ngay_ket_thuc_str=ngay_ket_thuc_str,
        ma_giao_dich=ma_giao_dich,
        bank_id=bank_id,
        bank_account=bank_account,
        momo_phone=momo_phone,
        account_holder=account_holder,
        vietqr_url=vietqr_url,
        momo_qr_data=momo_qr_data
    )


@public_bp.route("/thanh-toan-goi/<int:goi_id>", methods=["POST"])
def xac_nhan_thanh_toan(goi_id):
    saas_id = session.get("saas_account_id")
    if not saas_id:
        return redirect(url_for("public.login", account_type="SAAS"))

    goi = dao.get_service_plan(goi_id, active_only=True)
    if not goi:
        abort(404)

    phuong_thuc = request.form.get("phuong_thuc", "MOMO")
    ma_giao_dich = (request.form.get("ma_giao_dich") or f"TXN-{int(datetime.now().timestamp())}").strip()

    session["selected_plan_id"] = goi.id
    session["selected_payment_method"] = phuong_thuc
    session["subscription_status"] = "ACTIVE"

    ten_kenh = "Ví điện tử MoMo" if phuong_thuc == "MOMO" else "Chuyển khoản Ngân hàng (VietQR)"
    flash(
        f"Thanh toán thành công {goi.gia:,.0f}đ qua {ten_kenh} (Mã GD: {ma_giao_dich}). Gói '{goi.ten_goi}' đã sẵn sàng kích hoạt!",
        "success"
    )
    return redirect(url_for("public.home"))


@public_bp.route("/huy-thanh-toan", methods=["GET"])
def huy_thanh_toan():
    session["subscription_status"] = "CANCELLED"
    return redirect(url_for("public.home") + "#bang-gia")

@platform_admin_bp.route("/logout", methods=["POST"])
@platform_required
def logout():
    _audit("LOGOUT", "AdminNYSaaS", session.get("platform_admin_id"), "Đăng xuất")
    session.pop("platform_admin_id", None)
    session.pop("platform_admin_name", None)
    return redirect(url_for("platform_admin.login"))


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
    return render_template("saas/platform_admin/dashboard_admin_nysaas.html", total_accounts=total_accounts,
        total_stores=total_stores, active_stores=active_stores,
        suspended_stores=suspended_stores, expiring=expiring, expired=expired,
        recent_stores=recent_stores, recent_payments=recent_payments)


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


@platform_admin_bp.route("/payments")
@platform_required
def payments():
    status = request.args.get("status") or ""
    query = ThanhToan.query
    if status:
        query = query.filter(ThanhToan.trang_thai == status)
    rows = query.order_by(ThanhToan.created_at.desc()).all()
    return render_template("saas/platform_admin/payments.html", rows=rows, status=status)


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

@nysaas_bp.route("/")
@saas_required
def dashboard():
    account_id = session["saas_account_id"]

    account = db.session.get(TaiKhoanSaaS, account_id)

    stores = CuaHang.query.filter_by(
        tai_khoan_saas_id=account_id
    ).all()

    return render_template(
        "saas/nysaas/dashboard_admin_nysaas.html",
        account=account,
        stores=stores
    )

# Lưu ý:
# - nysaas_bp dành cho các route của chủ tài khoản SaaS (Khu vực 2).
# - platform_admin_bp chứa các route Platform Admin (Khu vực 4) ở phía trên.
# - Hai Blueprint dùng session key riêng; không dùng chung Flask-Login của User cửa hàng.
