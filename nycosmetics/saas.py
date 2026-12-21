"""
NYSaaS - Route cho Khu vực 2 (SaaS Dashboard) và Khu vực 4 (Platform Admin).
Đăng nhập độc lập bằng session platform_admin_id, không dùng chung phiên User cửa hàng.
"""
import re
import os
import uuid
import secrets
from types import SimpleNamespace

import unicodedata

from datetime import datetime, timedelta
from functools import wraps
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from flask import Blueprint, render_template, request, redirect, url_for, flash, session, abort, current_app, jsonify
from flask_mail import Message
from markupsafe import Markup
from sqlalchemy import or_, text, func
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from nycosmetics import db, dao
from nycosmetics.models import (
    AdminNYSaaS, TaiKhoanSaaS, CuaHang, GoiDichVu,
    DangKyDichVu, ThanhToan, CauHinhGiaoDien, Admin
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

otp_storage = {}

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

@public_bp.route("/api/nysaas/send-otp", methods=["POST"])
def send_saas_otp():
    data = request.get_json(silent=True) or {}

    username = (data.get("username") or "").strip()
    email = (data.get("email") or "").strip().lower()
    account_type = (data.get("account_type") or "SAAS").strip()

    # 1. Kiểm tra dữ liệu
    if not username or not email:
        return jsonify({
            "success": False,
            "message": "Vui lòng nhập Username và Email!"
        })

    # 2. Xác định loại tài khoản
    if account_type == "SAAS":
        user = TaiKhoanSaaS.query.filter_by(
            username=username,
            email=email
        ).first()

        ten_nguoi_dung = user.ho_ten if user else None

    elif account_type == "PLATFORM_ADMIN":
        user = AdminNYSaaS.query.filter_by(
            username=username,
            email=email
        ).first()

        ten_nguoi_dung = user.ho_ten if user else None

    else:
        return jsonify({
            "success": False,
            "message": "Loại tài khoản không hợp lệ!"
        })

    # 3. Kiểm tra username và email có khớp không
    if not user:
        return jsonify({
            "success": False,
            "message": "Username hoặc Email không chính xác!"
        })

    # 4. Kiểm tra trạng thái tài khoản
    if user.trang_thai != "ACTIVE":
        return jsonify({
            "success": False,
            "message": "Tài khoản hiện không hoạt động!"
        })

    try:
        # 5. Tạo OTP 6 chữ số
        otp_code = str(secrets.randbelow(900000) + 100000)

        # 6. Lưu OTP và thời gian hết hạn
        otp_key = (account_type, username, email)

        otp_storage[otp_key] = {
            "code": otp_code,
            "expires_at": datetime.utcnow() + timedelta(minutes=5)
        }

        # 7. Lấy Mail đã cấu hình trong Flask
        mail = current_app.extensions.get("mail")

        if not mail:
            return jsonify({
                "success": False,
                "message": "Hệ thống gửi email chưa được cấu hình!"
            })

        # 8. Soạn email
        msg = Message(
            subject="[NYSaaS] Mã OTP đặt lại mật khẩu",
            recipients=[email],
            body=(
                f"Chào {ten_nguoi_dung},\n\n"
                f"Mã OTP đặt lại mật khẩu NYSaaS của bạn là: "
                f"{otp_code}\n\n"
                f"Mã OTP có hiệu lực trong 5 phút.\n"
                f"Vui lòng không chia sẻ mã này với bất kỳ ai.\n\n"
                f"Nếu bạn không yêu cầu đặt lại mật khẩu, "
                f"hãy bỏ qua email này."
            )
        )

        mail.send(msg)

        return jsonify({
            "success": True,
            "message": "OTP đã được gửi! Vui lòng kiểm tra email."
        })

    except Exception as e:
        print("Lỗi gửi OTP NYSaaS:", e)

        # Xóa OTP nếu gửi email thất bại
        otp_storage.pop(
            (account_type, username, email),
            None
        )

        return jsonify({
            "success": False,
            "message": "Không thể gửi email OTP. Vui lòng thử lại sau!"
        })

@public_bp.route("/api/nysaas/verify-reset", methods=["POST"])
def verify_saas_reset():
    data = request.get_json(silent=True) or {}

    username = (data.get("username") or "").strip()
    email = (data.get("email") or "").strip().lower()
    account_type = (data.get("account_type") or "SAAS").strip()

    otp_input = (data.get("otp") or "").strip()
    new_password = data.get("new_password") or ""
    confirm_password = data.get("confirm_password") or ""

    # 1. Kiểm tra dữ liệu
    if not username or not email or not otp_input:
        return jsonify({
            "success": False,
            "message": "Vui lòng nhập đầy đủ thông tin!"
        })

    # 2. Kiểm tra mật khẩu
    password_pattern = (
        r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)"
        r"(?=.*[@$!%*?&])[A-Za-z\d@$!%*?&]{8,}$"
    )

    if not re.match(password_pattern, new_password):
        return jsonify({
            "success": False,
            "message": (
                "Mật khẩu phải có ít nhất 8 ký tự, gồm chữ hoa, "
                "chữ thường, số và ký tự đặc biệt."
            )
        })

    if new_password != confirm_password:
        return jsonify({
            "success": False,
            "message": "Mật khẩu nhập lại không khớp!"
        })

    # 3. Kiểm tra loại tài khoản
    if account_type == "SAAS":
        model = TaiKhoanSaaS

    elif account_type == "PLATFORM_ADMIN":
        model = AdminNYSaaS

    else:
        return jsonify({
            "success": False,
            "message": "Loại tài khoản không hợp lệ!"
        })

    # 4. Kiểm tra tài khoản tồn tại
    user = model.query.filter_by(
        username=username,
        email=email
    ).first()

    if not user:
        return jsonify({
            "success": False,
            "message": "Thông tin tài khoản không chính xác!"
        })

    # 5. Kiểm tra OTP
    otp_key = (account_type, username, email)
    otp_data = otp_storage.get(otp_key)

    if not otp_data:
        return jsonify({
            "success": False,
            "message": "Mã OTP không tồn tại hoặc đã hết hạn!"
        })

    if datetime.utcnow() > otp_data["expires_at"]:
        otp_storage.pop(otp_key, None)

        return jsonify({
            "success": False,
            "message": "Mã OTP đã hết hạn! Vui lòng gửi lại mã mới."
        })

    if otp_data["code"] != otp_input:
        return jsonify({
            "success": False,
            "message": "Mã OTP không chính xác!"
        })

    # 6. Cập nhật mật khẩu
    try:
        user.password = generate_password_hash(new_password)

        db.session.commit()

        # 7. Xóa OTP sau khi sử dụng thành công
        otp_storage.pop(otp_key, None)

        return jsonify({
            "success": True,
            "message": "Đổi mật khẩu thành công! Hãy đăng nhập lại."
        })

    except Exception as e:
        db.session.rollback()
        print("Lỗi đổi mật khẩu NYSaaS:", e)

        return jsonify({
            "success": False,
            "message": "Lỗi hệ thống khi cập nhật mật khẩu!"
        })

@public_bp.route("/register", methods=["GET", "POST"])
def register():
    error = None

    if request.method == "POST":

        # 1. Lấy dữ liệu từ form
        ho_ten = (request.form.get("ho_ten") or "").strip()
        username = (request.form.get("username") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        so_dien_thoai = (request.form.get("so_dien_thoai") or "").strip()

        password = request.form.get("password") or ""
        confirm = request.form.get("confirm") or ""

        # 2. Quy tắc mật khẩu
        password_pattern = (
            r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)"
            r"(?=.*[@$!%*?&])[A-Za-z\d@$!%*?&]{8,}$"
        )

        # 3. Kiểm tra dữ liệu bắt buộc
        if not ho_ten:
            error = "Họ tên không được để trống!"

        elif not username:
            error = "Tên tài khoản không được để trống!"

        elif not email:
            error = "Email không được để trống!"

        elif not password:
            error = "Mật khẩu không được để trống!"

        elif not confirm:
            error = "Vui lòng nhập lại mật khẩu!"

        # 4. Kiểm tra username
        elif " " in username:
            error = "Tên tài khoản không được chứa khoảng trắng!"

        elif not re.match(r"^[A-Za-z0-9]+$", username):
            error = "Tên tài khoản không được chứa ký tự đặc biệt!"

        # 5. Kiểm tra email
        elif not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            error = "Định dạng email không hợp lệ!"

        # 6. Kiểm tra số điện thoại
        elif so_dien_thoai and not re.match(r"^0\d{9,10}$", so_dien_thoai):
            error = "Số điện thoại không hợp lệ!"

        # 7. Kiểm tra độ mạnh mật khẩu
        elif not re.match(password_pattern, password):
            error = (
                "Mật khẩu phải có ít nhất 8 ký tự, "
                "gồm chữ hoa, chữ thường, số và ký tự đặc biệt."
            )

        # 8. Kiểm tra mật khẩu nhập lại
        elif password != confirm:
            error = "Mật khẩu xác nhận không khớp!"

        else:
            # 9. Kiểm tra username đã tồn tại
            username_exists = TaiKhoanSaaS.query.filter_by(
                username=username
            ).first()

            if username_exists:
                error = "Tên đăng nhập này đã tồn tại! Vui lòng chọn tên khác."

            else:
                # 10. Kiểm tra email đã tồn tại
                email_exists = TaiKhoanSaaS.query.filter_by(
                    email=email
                ).first()

                if email_exists:
                    error = "Email này đã được sử dụng!"

                else:
                    # 11. Kiểm tra số điện thoại đã tồn tại
                    if so_dien_thoai:
                        phone_exists = TaiKhoanSaaS.query.filter_by(
                            so_dien_thoai=so_dien_thoai
                        ).first()

                        if phone_exists:
                            error = "Số điện thoại này đã được sử dụng!"

                    # 12. Tạo tài khoản NYSaaS
                    if not error:
                        try:
                            acc = TaiKhoanSaaS(
                                username=username,
                                password=generate_password_hash(password),
                                ho_ten=ho_ten,
                                email=email,
                                so_dien_thoai=so_dien_thoai or None,
                                trang_thai="ACTIVE",
                            )

                            db.session.add(acc)
                            db.session.commit()

                            flash(
                                "Đăng ký tài khoản NYSaaS thành công! "
                                "Vui lòng đăng nhập.",
                                "success"
                            )

                            return redirect(
                                url_for(
                                    "public.login",
                                    account_type="SAAS"
                                )
                            )

                        except Exception as e:
                            db.session.rollback()
                            print("Lỗi đăng ký NYSaaS:", e)

                            error = (
                                "Hệ thống đang có lỗi! "
                                "Vui lòng quay lại sau!"
                            )

    return render_template(
        "saas/nysaas/register.html",
        error=error
    )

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

            # TRƯỜNG HỢP 1: Đăng ký gói lần đầu, chưa có cửa hàng
            if dang_ky.cua_hang_id is None:

                link_tiep_theo = url_for("nysaas.create_store")

                noi_dung = (
                    f"{ten_goi} của bạn đã được kích hoạt thành công. "
                    f'<a href="{link_tiep_theo}" '
                    f'class="alert-link fw-bold">'
                    "Hãy tạo cửa hàng của bạn ngay!"
                    "</a>"
                )

            # TRƯỜNG HỢP 2: Mua gói mới cho cửa hàng hiện có
            else:
                link_tiep_theo = url_for("nysaas.quan_ly_cua_hang")
                noi_dung = (
                    f"{ten_goi} đã được kích hoạt thành công cho cửa hàng của bạn. "
                    f'<a href="{link_tiep_theo}" '
                    f'class="alert-link fw-bold">'
                    "Tiếp tục quản lý cửa hàng ngay!"
                    "</a>"
                )

            flash(Markup(noi_dung), "success")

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

    # 6.1. Lấy danh sách cửa hàng có gói sắp hết hạn
    expiring_store_subscriptions = (
        DangKyDichVu.query
        .join(
            CuaHang,
            DangKyDichVu.cua_hang_id == CuaHang.id
        )
        .filter(
            DangKyDichVu.tai_khoan_saas_id == saas_id,
            DangKyDichVu.cua_hang_id.isnot(None),
            DangKyDichVu.trang_thai == "ACTIVE",
            DangKyDichVu.ngay_bat_dau <= now,
            DangKyDichVu.ngay_ket_thuc > now,
            DangKyDichVu.ngay_ket_thuc <= seven_days_later
        )
        .order_by(
            DangKyDichVu.ngay_ket_thuc.asc()
        )
        .all()
    )

    # Tránh thông báo trùng cửa hàng nếu dữ liệu cũ có nhiều đăng ký ACTIVE
    expiring_by_store = {}

    for dang_ky in expiring_store_subscriptions:
        if dang_ky.cua_hang_id not in expiring_by_store:
            expiring_by_store[dang_ky.cua_hang_id] = dang_ky

    expiring_store_subscriptions = list(
        expiring_by_store.values()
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
        expiring_store_subscriptions=expiring_store_subscriptions,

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

    saas_id = session.get("saas_account_id")

    keyword = (request.args.get("q") or "").strip()
    status_filter = request.args.get("status", "")
    plan_filter = request.args.get("plan_filter", "ALL")
    page = request.args.get("page", 1, type=int)

    now = datetime.utcnow()
    seven_days_later = now + timedelta(days=7)

    try:
        # =====================================================
        # 1. LẤY TẤT CẢ CỬA HÀNG THUỘC TÀI KHOẢN SaaS
        # =====================================================

        cua_hangs = CuaHang.query.filter_by(
            tai_khoan_saas_id=saas_id
        ).all()

        store_ids = [store.id for store in cua_hangs]

        # =====================================================
        # 2. ĐÁNH DẤU CÁC ĐĂNG KÝ ĐÃ HẾT HẠN
        # =====================================================

        if store_ids:
            DangKyDichVu.query.filter(
                DangKyDichVu.cua_hang_id.in_(store_ids),
                DangKyDichVu.trang_thai == "ACTIVE",
                DangKyDichVu.ngay_ket_thuc.isnot(None),
                DangKyDichVu.ngay_ket_thuc <= now
            ).update(
                {"trang_thai": "EXPIRED"},
                synchronize_session=False
            )

        # =====================================================
        # 3. LẤY CÁC GÓI ACTIVE CÒN HIỆU LỰC
        # =====================================================

        active_subscriptions = []

        if store_ids:
            active_subscriptions = (
                DangKyDichVu.query
                .filter(
                    DangKyDichVu.cua_hang_id.in_(store_ids),
                    DangKyDichVu.trang_thai == "ACTIVE",
                    DangKyDichVu.ngay_bat_dau <= now,
                    db.or_(
                        DangKyDichVu.ngay_ket_thuc.is_(None),
                        DangKyDichVu.ngay_ket_thuc > now
                    )
                )
                .order_by(DangKyDichVu.id.desc())
                .all()
            )

        # =====================================================
        # 4. LẤY ĐĂNG KÝ MỚI NHẤT CỦA TỪNG CỬA HÀNG
        # =====================================================

        subscription_by_store = {}

        for sub in active_subscriptions:
            if sub.cua_hang_id not in subscription_by_store:
                subscription_by_store[sub.cua_hang_id] = sub

        # =====================================================
        # 5. ĐỒNG BỘ TRẠNG THÁI CỬA HÀNG THEO GÓI DỊCH VỤ
        # =====================================================

        for store in cua_hangs:

            subscription = subscription_by_store.get(store.id)

            # Không tự động thay đổi cửa hàng đã đóng
            if store.trang_thai == "CLOSED":
                continue

            # Không còn gói dịch vụ hiệu lực
            if subscription is None:
                store.trang_thai = "READ_ONLY"

            # Đã có gói dịch vụ hiệu lực
            elif store.trang_thai == "READ_ONLY":
                store.trang_thai = "ACTIVE"

        db.session.flush()

        # =====================================================
        # 6. LẤY DANH SÁCH CỬA HÀNG ĐÃ CÓ TÀI KHOẢN ADMIN
        # =====================================================

        stores_with_admin = set()

        if store_ids:
            admin_store_ids = (
                db.session.query(Admin.cua_hang_id)
                .filter(
                    Admin.cua_hang_id.in_(store_ids)
                )
                .distinct()
                .all()
            )

            stores_with_admin = {
                item[0] for item in admin_store_ids
            }

        # =====================================================
        # 7. SUBQUERY LẤY ĐĂNG KÝ ACTIVE MỚI NHẤT
        #    CỦA TỪNG CỬA HÀNG
        # =====================================================

        latest_subscription = (
            db.session.query(
                DangKyDichVu.cua_hang_id.label("store_id"),
                db.func.max(DangKyDichVu.id).label("subscription_id")
            )
            .filter(
                DangKyDichVu.cua_hang_id.in_(store_ids or [-1]),
                DangKyDichVu.trang_thai == "ACTIVE",
                DangKyDichVu.ngay_bat_dau <= now,
                db.or_(
                    DangKyDichVu.ngay_ket_thuc.is_(None),
                    DangKyDichVu.ngay_ket_thuc > now
                )
            )
            .group_by(DangKyDichVu.cua_hang_id)
            .subquery()
        )

        # =====================================================
        # 8. TRUY VẤN CỬA HÀNG VÀ GÓI DỊCH VỤ
        #    OUTER JOIN ĐỂ KHÔNG LOẠI CỬA HÀNG HẾT HẠN
        # =====================================================

        query = (
            db.session.query(CuaHang, DangKyDichVu)
            .outerjoin(
                latest_subscription,
                CuaHang.id == latest_subscription.c.store_id
            )
            .outerjoin(
                DangKyDichVu,
                DangKyDichVu.id == latest_subscription.c.subscription_id
            )
            .filter(
                CuaHang.tai_khoan_saas_id == saas_id
            )
        )

        # =====================================================
        # 9. TÌM KIẾM THEO TÊN CỬA HÀNG
        # =====================================================

        if keyword:
            query = query.filter(
                CuaHang.ten_cua_hang.ilike(f"%{keyword}%")
            )

        # =====================================================
        # 10. LỌC TRẠNG THÁI CỬA HÀNG
        # =====================================================

        if status_filter in ["ACTIVE", "READ_ONLY", "CLOSED"]:
            query = query.filter(
                CuaHang.trang_thai == status_filter
            )

        # =====================================================
        # 11. LỌC CỬA HÀNG SẮP HẾT HẠN TRONG 7 NGÀY
        # =====================================================

        if plan_filter == "EXPIRING":
            query = query.filter(
                DangKyDichVu.id.isnot(None),
                DangKyDichVu.ngay_ket_thuc.isnot(None),
                DangKyDichVu.ngay_ket_thuc > now,
                DangKyDichVu.ngay_ket_thuc <= seven_days_later
            )

        # =====================================================
        # 12. SẮP XẾP VÀ PHÂN TRANG
        # =====================================================

        query = query.order_by(
            CuaHang.created_at.desc()
        )

        pagination = query.paginate(
            page=page,
            per_page=10,
            error_out=False
        )

        rows = pagination.items

        # =====================================================
        # 13. LƯU CÁC THAY ĐỔI TRẠNG THÁI
        # =====================================================

        db.session.commit()

        # =====================================================
        # 14. TRẢ DỮ LIỆU CHO TEMPLATE
        # =====================================================

        return render_template(
            "saas/nysaas/store_management.html",
            rows=rows,
            pagination=pagination,
            q=keyword,
            status_filter=status_filter,
            plan_filter=plan_filter,
            stores_with_admin=stores_with_admin
        )

    except Exception:
        db.session.rollback()
        raise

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

    # Kiểm tra cửa hàng đã có Admin chưa
    existing_admin = Admin.query.filter_by(
        cua_hang_id=cua_hang.id
    ).first()

    if existing_admin:
        flash(
            f"Cửa hàng {cua_hang.ten_cua_hang} đã có tài khoản Admin!",
            "warning"
        )
        return redirect(url_for("nysaas.quan_ly_cua_hang"))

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

@nysaas_bp.route(
    "/store-management/<int:store_id>/buy-plan",
    methods=["GET", "POST"]
)
@saas_required
def mua_goi_cho_cua_hang(store_id):

    saas_id = session.get("saas_account_id")

    # Kiểm tra cửa hàng thuộc tài khoản SaaS hiện tại
    store = CuaHang.query.filter_by(
        id=store_id,
        tai_khoan_saas_id=saas_id
    ).first_or_404()

    if request.method == "POST":

        goi_id = request.form.get("goi_id", type=int)

        goi = GoiDichVu.query.filter_by(
            id=goi_id,
            trang_thai="ACTIVE"
        ).first()

        if not goi:
            flash("Gói dịch vụ không hợp lệ.", "danger")
            return redirect(
                url_for(
                    "nysaas.mua_goi_cho_cua_hang",
                    store_id=store.id
                )
            )

        try:
            # Không cho tạo nhiều yêu cầu chờ thanh toán
            pending = DangKyDichVu.query.filter_by(
                cua_hang_id=store.id,
                tai_khoan_saas_id=saas_id,
                trang_thai="PENDING"
            ).first()

            if pending:
                pending_payment = ThanhToan.query.filter_by(
                    dang_ky_id=pending.id,
                    trang_thai="PENDING"
                ).first()

                if pending_payment:
                    session["pending_subscription_id"] = pending.id

                    return redirect(
                        url_for(
                            "nysaas.thanh_toan_goi",
                            goi_id=pending.goi_dich_vu_id
                        )
                    )

            # Lấy gói hiện tại để lưu lịch sử liên kết
            current_subscription = DangKyDichVu.query.filter_by(
                cua_hang_id=store.id,
                trang_thai="ACTIVE"
            ).order_by(
                DangKyDichVu.ngay_bat_dau.desc()
            ).first()

            # Tạo đăng ký cho chính cửa hàng này
            dang_ky = DangKyDichVu(
                tai_khoan_saas_id=saas_id,
                cua_hang_id=store.id,
                goi_dich_vu_id=goi.id,

                dang_ky_truoc_id=(
                    current_subscription.id
                    if current_subscription else None
                ),

                gia_tai_thoi_diem_dang_ky=goi.gia,

                thoi_han_ngay_tai_thoi_diem_dang_ky=(
                    goi.thoi_han_ngay
                ),

                ngay_bat_dau=None,
                ngay_ket_thuc=None,
                trang_thai="PENDING"
            )

            db.session.add(dang_ky)
            db.session.flush()

            # Tạo thanh toán
            ma_giao_dich = (
                f"NYSAAS-STORE{store.id}-"
                f"G{goi.id}-"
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

            session["pending_subscription_id"] = dang_ky.id

            flash(
                "Đã tạo yêu cầu mua gói dịch vụ. Vui lòng thanh toán.",
                "success"
            )

            return redirect(
                url_for(
                    "nysaas.thanh_toan_goi",
                    goi_id=goi.id
                )
            )

        except Exception:
            db.session.rollback()
            current_app.logger.exception(
                "Lỗi tạo yêu cầu mua gói cho cửa hàng"
            )
            flash(
                "Không thể tạo yêu cầu mua gói. Vui lòng thử lại.",
                "danger"
            )

    goi_dich_vus = GoiDichVu.query.filter_by(
        trang_thai="ACTIVE"
    ).order_by(
        GoiDichVu.gia.asc()
    ).all()

    current_subscription = DangKyDichVu.query.filter_by(
        cua_hang_id=store.id,
        trang_thai="ACTIVE"
    ).order_by(
        DangKyDichVu.ngay_bat_dau.desc()
    ).first()

    return render_template(
        "saas/nysaas/buy_plan.html",
        store=store,
        goi_dich_vus=goi_dich_vus,
        current_subscription=current_subscription
    )

@nysaas_bp.route(
    "/store-management/<int:store_id>/toggle-status",
    methods=["POST"]
)
@saas_required
def doi_trang_thai_cua_hang(store_id):

    saas_id = session.get("saas_account_id")

    store = CuaHang.query.filter_by(
        id=store_id,
        tai_khoan_saas_id=saas_id
    ).first_or_404()

    now = datetime.utcnow()

    try:

        # ĐANG ĐÓNG → MỞ LẠI
        if store.trang_thai == "CLOSED":

            # Kiểm tra gói còn hiệu lực
            subscription = DangKyDichVu.query.filter(
                DangKyDichVu.cua_hang_id == store.id,
                DangKyDichVu.tai_khoan_saas_id == saas_id,
                DangKyDichVu.trang_thai == "ACTIVE",
                DangKyDichVu.ngay_bat_dau <= now,
                db.or_(
                    DangKyDichVu.ngay_ket_thuc.is_(None),
                    DangKyDichVu.ngay_ket_thuc > now
                )
            ).order_by(
                DangKyDichVu.id.desc()
            ).first()

            if not subscription:
                flash(
                    "Không thể mở lại cửa hàng vì gói dịch vụ đã hết hạn. "
                    "Vui lòng mua gói mới trước!",
                    "warning"
                )

                return redirect(
                    url_for("nysaas.quan_ly_cua_hang")
                )

            store.trang_thai = "ACTIVE"

            flash(
                f"Đã mở lại cửa hàng {store.ten_cua_hang}!",
                "success"
            )

        # ĐANG HOẠT ĐỘNG / READ_ONLY → ĐÓNG
        else:

            store.trang_thai = "CLOSED"

            flash(
                f"Đã đóng cửa hàng {store.ten_cua_hang}!",
                "success"
            )

        db.session.commit()

    except Exception:
        db.session.rollback()
        raise

    return redirect(
        url_for("nysaas.quan_ly_cua_hang")
    )

@nysaas_bp.route("/registration-history")
@saas_required
def lich_su_dang_ky():

    # =========================================
    # 1. LẤY THÔNG TIN TÀI KHOẢN
    # =========================================

    saas_id = session.get("saas_account_id")

    page = request.args.get(
        "page", 1, type=int
    )

    q = request.args.get(
        "q", ""
    ).strip()

    trang_thai = request.args.get(
        "trang_thai", ""
    ).strip().upper()

    page = max(page, 1)

    # Chỉ chấp nhận các trạng thái hợp lệ
    valid_statuses = [
        "PENDING",
        "ACTIVE",
        "EXPIRED",
        "CANCELLED",
        "FAILED"
    ]

    if trang_thai not in valid_statuses:
        trang_thai = ""

    # =========================================
    # 2. TRUY VẤN LỊCH SỬ ĐĂNG KÝ
    # =========================================

    base_query = DangKyDichVu.query.filter(
        DangKyDichVu.tai_khoan_saas_id == saas_id
    )

    # Tìm kiếm theo tên gói hoặc tên cửa hàng
    if q:
        keyword = f"%{q}%"

        base_query = base_query.filter(
            or_(
                DangKyDichVu.goi_dich_vu.has(
                    GoiDichVu.ten_goi.ilike(keyword)
                ),
                DangKyDichVu.cua_hang.has(
                    CuaHang.ten_cua_hang.ilike(keyword)
                )
            )
        )

    # Lọc trạng thái
    query = base_query

    if trang_thai:
        query = query.filter(
            DangKyDichVu.trang_thai == trang_thai
        )

    # Sắp xếp mới nhất trước
    query = query.order_by(
        DangKyDichVu.created_at.desc()
    )

    # =========================================
    # 3. PHÂN TRANG
    # =========================================

    pagination = query.paginate(
        page=page,
        per_page=10,
        error_out=False
    )

    rows = pagination.items

    # =========================================
    # 4. THỐNG KÊ LỊCH SỬ ĐĂNG KÝ
    # =========================================

    total_registrations = base_query.count()

    active_registrations = base_query.filter(
        DangKyDichVu.trang_thai == "ACTIVE"
    ).count()

    pending_registrations = base_query.filter(
        DangKyDichVu.trang_thai == "PENDING"
    ).count()

    expired_registrations = base_query.filter(
        DangKyDichVu.trang_thai == "EXPIRED"
    ).count()

    cancelled_registrations = base_query.filter(
        DangKyDichVu.trang_thai == "CANCELLED"
    ).count()

    failed_registrations = base_query.filter(
        DangKyDichVu.trang_thai == "FAILED"
    ).count()

    return render_template(
        "saas/nysaas/registration_history.html",

        rows=rows,
        pagination=pagination,

        q=q,
        trang_thai=trang_thai,

        total_registrations=total_registrations,
        active_registrations=active_registrations,
        pending_registrations=pending_registrations,
        expired_registrations=expired_registrations,
        cancelled_registrations=cancelled_registrations,
        failed_registrations=failed_registrations
    )


import re
from werkzeug.security import generate_password_hash

@nysaas_bp.route('/account', methods=['GET', 'POST'])
@saas_required
def account():
    saas_account_id = session.get('saas_account_id')

    if not saas_account_id:
        return redirect(
            url_for('public.login', account_type='SAAS')
        )

    tai_khoan = TaiKhoanSaaS.query.get_or_404(saas_account_id)

    if request.method == 'POST':

        # 1. Lấy dữ liệu
        username = request.form.get('username', '').strip()
        ho_ten = request.form.get('ho_ten', '').strip()
        so_dien_thoai = request.form.get(
            'so_dien_thoai', ''
        ).strip()
        email = request.form.get('email', '').strip().lower()

        mat_khau_moi = request.form.get(
            'mat_khau_moi', ''
        )
        xac_nhan_mat_khau = request.form.get(
            'xac_nhan_mat_khau', ''
        )

        # 2. Kiểm tra các trường bắt buộc
        if not username or not ho_ten or not email:
            flash(
                'Vui lòng nhập đầy đủ Tên đăng nhập, Họ tên và Email!',
                'danger'
            )
            return redirect(url_for('nysaas.account'))

        # 3. Kiểm tra Username
        username_pattern = r'^[A-Za-z0-9]+$'

        if not re.match(username_pattern, username):
            flash(
                'Tên đăng nhập chỉ được chứa chữ cái và chữ số, '
                'không chứa khoảng trắng hoặc ký tự đặc biệt!',
                'danger'
            )
            return redirect(url_for('nysaas.account'))

        if len(username) > 100:
            flash(
                'Tên đăng nhập không được vượt quá 100 ký tự!',
                'danger'
            )
            return redirect(url_for('nysaas.account'))

        # 4. Kiểm tra Username trùng
        existing_username = TaiKhoanSaaS.query.filter(
            TaiKhoanSaaS.username == username,
            TaiKhoanSaaS.id != tai_khoan.id
        ).first()

        if existing_username:
            flash(
                'Tên đăng nhập này đã được sử dụng!',
                'danger'
            )
            return redirect(url_for('nysaas.account'))

        # 5. Kiểm tra họ tên
        if len(ho_ten) > 150:
            flash(
                'Họ tên không được vượt quá 150 ký tự!',
                'danger'
            )
            return redirect(url_for('nysaas.account'))

        # 6. Kiểm tra Email
        email_pattern = (
            r'^[a-zA-Z0-9._%+-]+'
            r'@[a-zA-Z0-9.-]+'
            r'\.[a-zA-Z]{2,}$'
        )
        if not re.match(email_pattern, email):
            flash(
                'Email không đúng định dạng!',
                'danger'
            )
            return redirect(url_for('nysaas.account'))

        if len(email) > 150:
            flash(
                'Email không được vượt quá 150 ký tự!',
                'danger'
            )
            return redirect(url_for('nysaas.account'))

        existing_email = TaiKhoanSaaS.query.filter(
            TaiKhoanSaaS.email == email,
            TaiKhoanSaaS.id != tai_khoan.id
        ).first()

        if existing_email:
            flash(
                'Email này đã được sử dụng bởi tài khoản khác!',
                'danger'
            )
            return redirect(url_for('nysaas.account'))

        # 7. Kiểm tra số điện thoại (không bắt buộc)
        if so_dien_thoai:
            phone_pattern = r'^0\d{9}$'

            if not re.match(phone_pattern, so_dien_thoai):
                flash(
                    'Số điện thoại phải bắt đầu bằng 0 '
                    'và có 10 chữ số!',
                    'danger'
                )
                return redirect(url_for('nysaas.account'))

            existing_phone = TaiKhoanSaaS.query.filter(
                TaiKhoanSaaS.so_dien_thoai == so_dien_thoai,
                TaiKhoanSaaS.id != tai_khoan.id
            ).first()

            if existing_phone:
                flash(
                    'Số điện thoại này đã được sử dụng!',
                    'danger'
                )
                return redirect(url_for('nysaas.account'))

        # 8. Kiểm tra mật khẩu mới
        # Nếu cả hai ô trống thì giữ nguyên mật khẩu cũ
        if mat_khau_moi or xac_nhan_mat_khau:

            if not mat_khau_moi or not xac_nhan_mat_khau:
                flash(
                    'Vui lòng nhập đầy đủ mật khẩu mới '
                    'và xác nhận mật khẩu!',
                    'danger'
                )
                return redirect(url_for('nysaas.account'))

            password_pattern = (
                r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)'
                r'(?=.*[@$!%*?&])'
                r'[A-Za-z\d@$!%*?&]{8,}$'
            )

            if not re.match(password_pattern, mat_khau_moi):
                flash(
                    'Mật khẩu phải có ít nhất 8 ký tự, '
                    'gồm chữ hoa, chữ thường, số '
                    'và ký tự đặc biệt (@$!%*?&)!',
                    'danger'
                )
                return redirect(url_for('nysaas.account'))

            if mat_khau_moi != xac_nhan_mat_khau:
                flash(
                    'Mật khẩu mới và xác nhận mật khẩu không khớp!',
                    'danger'
                )
                return redirect(url_for('nysaas.account'))

        # 9. Cập nhật tài khoản
        try:
            tai_khoan.username = username
            tai_khoan.ho_ten = ho_ten
            tai_khoan.so_dien_thoai = so_dien_thoai or None
            tai_khoan.email = email

            # Chỉ đổi mật khẩu khi người dùng nhập mật khẩu mới
            if mat_khau_moi:
                tai_khoan.password = generate_password_hash(
                    mat_khau_moi
                )

            db.session.commit()

            # Cập nhật thông tin trong session
            session['saas_account_name'] = ho_ten

            flash(
                'Cập nhật thông tin tài khoản thành công!',
                'success'
            )

        except Exception as e:
            db.session.rollback()
            print('Lỗi cập nhật tài khoản NYSaaS:', e)

            flash(
                'Có lỗi xảy ra khi cập nhật tài khoản. '
                'Vui lòng thử lại!',
                'danger'
            )

        return redirect(url_for('nysaas.account'))

    return render_template(
        'saas/nysaas/account.html',
        tai_khoan=tai_khoan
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
@platform_required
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
    "/admin-payment-management/<int:thanh_toan_id>/update",
    methods=["POST"]
)
@platform_required
def cap_nhat_trang_thai_thanh_toan(thanh_toan_id):
    if not session.get("platform_admin_id"):
        return redirect(
            url_for("public.login", account_type="PLATFORM_ADMIN")
        )

    thanh_toan = ThanhToan.query.filter_by(
        id=thanh_toan_id
    ).with_for_update().first_or_404()

    dang_ky = DangKyDichVu.query.filter_by(
        id=thanh_toan.dang_ky_id
    ).with_for_update().first_or_404()

    if thanh_toan.trang_thai != "PENDING":
        flash(
            "Giao dịch đã được xử lý, không thể thay đổi trạng thái.",
            "warning"
        )
        return redirect(url_for("platform_admin.quan_ly_thanh_toan"))

    if dang_ky.trang_thai != "PENDING":
        flash(
            "Đăng ký dịch vụ không còn ở trạng thái chờ xử lý.",
            "warning"
        )
        return redirect(url_for("platform_admin.quan_ly_thanh_toan"))

    # Lấy trạng thái mới từ form
    trang_thai_moi = request.form.get("trang_thai")

    if trang_thai_moi not in ["SUCCESS", "FAILED"]:
        flash("Trạng thái thanh toán không hợp lệ.", "danger")
        return redirect(url_for("platform_admin.quan_ly_thanh_toan"))

    now = datetime.utcnow()

    try:
        if trang_thai_moi == "SUCCESS":
            # Nếu mua gói mới cho cửa hàng hiện có
            if dang_ky.cua_hang_id is not None:

                # Lấy các đăng ký đang ACTIVE của cùng cửa hàng
                dang_ky_cu_list = DangKyDichVu.query.filter(
                    DangKyDichVu.cua_hang_id == dang_ky.cua_hang_id,
                    DangKyDichVu.tai_khoan_saas_id == dang_ky.tai_khoan_saas_id,
                    DangKyDichVu.trang_thai == "ACTIVE",
                    DangKyDichVu.id != dang_ky.id
                ).with_for_update().all()

                # Kết thúc gói cũ
                for dang_ky_cu in dang_ky_cu_list:
                    dang_ky_cu.trang_thai = "CANCELLED"
                    dang_ky_cu.ngay_ket_thuc = now

                    dang_ky_cu.ly_do_ket_thuc = (
                        f"Được thay thế bởi đăng ký gói #{dang_ky.id}"
                    )

            thanh_toan.trang_thai = "SUCCESS"
            thanh_toan.ngay_thanh_toan = now

            dang_ky.trang_thai = "ACTIVE"
            dang_ky.ngay_bat_dau = now

            dang_ky.ngay_ket_thuc = now + timedelta(
                days=dang_ky.thoi_han_ngay_tai_thoi_diem_dang_ky
            )

            dang_ky.ly_do_ket_thuc = None
            dang_ky.da_thong_bao_ket_qua = False

            thong_bao = (
                "Xác nhận thanh toán thành công. "
                "Gói dịch vụ mới đã được kích hoạt."
            )
            loai_thong_bao = "success"

        elif trang_thai_moi == "FAILED":

            thanh_toan.trang_thai = "FAILED"

            dang_ky.trang_thai = "FAILED"
            dang_ky.da_thong_bao_ket_qua = False

            thong_bao = (
                "Thanh toán thất bại. "
                "Gói dịch vụ chưa được kích hoạt."
            )
            loai_thong_bao = "danger"

        db.session.commit()
        flash(thong_bao, loai_thong_bao)

    except Exception:
        db.session.rollback()
        raise

    return redirect(
        url_for("platform_admin.quan_ly_thanh_toan")
    )

@platform_admin_bp.route('/admin-plan-management', methods=['GET'])
@platform_required
def quan_ly_goi_dich_vu():
    if not session.get('platform_admin_id'):
        return redirect(url_for(
            'public.login',
            account_type='PLATFORM_ADMIN'
        ))

    q = request.args.get('q', '').strip()
    thoi_han = request.args.get('thoi_han', '').strip()
    don_vi = request.args.get('don_vi', 'ngay').strip()
    page = request.args.get('page', 1, type=int)

    # Truy vấn gốc
    query = GoiDichVu.query

    # Tìm kiếm theo tên gói
    if q:
        query = query.filter(
            GoiDichVu.ten_goi.ilike(f'%{q}%')
        )

    # Lọc theo thời hạn
    if thoi_han:
        try:
            so_luong = int(thoi_han)

            if so_luong > 0:
                if don_vi == 'thang':
                    so_ngay = so_luong * 30
                else:
                    so_ngay = so_luong

                query = query.filter(
                    GoiDichVu.thoi_han_ngay == so_ngay
                )
            else:
                thoi_han = ''

        except ValueError:
            thoi_han = ''

    # Sắp xếp và phân trang
    pagination = query.order_by(
        GoiDichVu.id.asc()
    ).paginate(
        page=page,
        per_page=10,
        error_out=False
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
        'saas/platform_admin/admin_plan_management.html',
        goi_dich_vus=pagination.items,
        pagination=pagination,
        q=q,
        thoi_han=thoi_han,
        don_vi=don_vi,
        pending_payments=pending_payments
    )

@platform_admin_bp.route('/admin-plan-management/add', methods=['POST'])
@platform_required
def them_goi_dich_vu():
    if not session.get('platform_admin_id'):
        return redirect(url_for('public.login', account_type='PLATFORM_ADMIN'))

    ten_goi = request.form.get('ten_goi', '').strip()
    gia = request.form.get('gia', 0, type=float)
    thoi_han_ngay = request.form.get('thoi_han_ngay', 30, type=int)
    gioi_han_nhan_vien = request.form.get('gioi_han_nhan_vien', type=int)
    gioi_han_san_pham = request.form.get('gioi_han_san_pham', type=int)
    mo_ta = request.form.get('mo_ta', '').strip()

    if not ten_goi:
        flash('Vui lòng nhập tên gói dịch vụ.', 'danger')
        return redirect(url_for('platform_admin.quan_ly_goi_dich_vu'))

    goi = GoiDichVu(
        ten_goi=ten_goi,
        gia=gia,
        thoi_han_ngay=thoi_han_ngay,
        gioi_han_nhan_vien=gioi_han_nhan_vien or None,
        gioi_han_san_pham=gioi_han_san_pham or None,
        mo_ta=mo_ta
    )
    db.session.add(goi)
    db.session.commit()
    flash(f'Đã thêm gói dịch vụ "{ten_goi}" thành công!', 'success')
    return redirect(url_for('platform_admin.quan_ly_goi_dich_vu'))

@platform_admin_bp.route('/admin-plan-management/<int:goi_id>/edit', methods=['POST'])
@platform_required
def sua_goi_dich_vu(goi_id):
    if not session.get('platform_admin_id'):
        return redirect(url_for('public.login', account_type='PLATFORM_ADMIN'))

    goi = GoiDichVu.query.get_or_404(goi_id)
    goi.ten_goi = request.form.get('ten_goi', goi.ten_goi).strip()
    goi.gia = request.form.get('gia', goi.gia, type=float)
    goi.thoi_han_ngay = request.form.get('thoi_han_ngay', goi.thoi_han_ngay, type=int)
    goi.gioi_han_nhan_vien = request.form.get('gioi_han_nhan_vien', type=int) or None
    goi.gioi_han_san_pham = request.form.get('gioi_han_san_pham', type=int) or None
    goi.mo_ta = request.form.get('mo_ta', '').strip()

    db.session.commit()
    flash(f'Đã cập nhật gói dịch vụ "{goi.ten_goi}" thành công!', 'success')
    return redirect(url_for('platform_admin.quan_ly_goi_dich_vu'))

@platform_admin_bp.route('/admin-store-management', methods=['GET'])
@platform_required
def quan_ly_cua_hang():
    if not session.get('platform_admin_id'):
        return redirect(
            url_for('public.login', account_type='PLATFORM_ADMIN')
        )

    # Lấy tham số tìm kiếm và lọc
    q = request.args.get('q', '').strip()
    tab = request.args.get('tab', 'all').strip().upper()

    page = request.args.get('page', 1, type=int)
    page = max(page, 1)

    # Query cửa hàng
    query = CuaHang.query

    # Tìm kiếm theo tên cửa hàng hoặc slug
    if q:
        keyword = f"%{q}%"
        query = query.filter(
            or_(
                CuaHang.ten_cua_hang.ilike(keyword),
                CuaHang.slug.ilike(keyword)
            )
        )

    # Lọc theo trạng thái cửa hàng
    if tab == 'ACTIVE':
        query = query.filter(CuaHang.trang_thai == 'ACTIVE')

    elif tab == 'READ_ONLY':
        query = query.filter(CuaHang.trang_thai == 'READ_ONLY')

    elif tab == 'CLOSED':
        query = query.filter(CuaHang.trang_thai == 'CLOSED')

    else:
        tab = 'ALL'

    # Sắp xếp và phân trang
    pagination = query.order_by(
        CuaHang.id.desc()
    ).paginate(
        page=page,
        per_page=10,
        error_out=False
    )

    stores = pagination.items

    # Thống kê số lượng theo trạng thái
    base_query = CuaHang.query

    if q:
        keyword = f"%{q}%"
        base_query = base_query.filter(
            or_(
                CuaHang.ten_cua_hang.ilike(keyword),
                CuaHang.slug.ilike(keyword)
            )
        )

    total_stores = base_query.count()

    active_stores = base_query.filter(
        CuaHang.trang_thai == 'ACTIVE'
    ).count()

    expired_stores = base_query.filter(
        CuaHang.trang_thai == 'READ_ONLY'
    ).count()

    closed_stores = base_query.filter(
        CuaHang.trang_thai == 'CLOSED'
    ).count()

    # ĐẾM SỐ GIAO DỊCH ĐANG CHỜ XỬ LÝ
    pending_payments = (
        ThanhToan.query
        .filter(
            ThanhToan.trang_thai == "PENDING"
        )
        .count()
    )

    return render_template(
        'saas/platform_admin/admin_store_management.html',
        stores=stores,
        pagination=pagination,
        q=q,
        tab=tab,
        total_stores=total_stores,
        active_stores=active_stores,
        expired_stores=expired_stores,
        closed_stores=closed_stores,
        now=datetime.now(),
        pending_payments=pending_payments,
    )

@platform_admin_bp.route('/admin-account-management', methods=['GET'])
@platform_required
def quan_ly_tai_khoan():

    # Lấy tham số tìm kiếm và phân trang
    search = request.args.get('search', '').strip()
    current_tab = request.args.get('tab', 'ALL')
    page = request.args.get('page', 1, type=int)

    per_page = 10

    # ==========================
    # 1. QUERY KHÁCH HÀNG
    # ==========================

    customer_query = TaiKhoanSaaS.query

    if search:
        customer_query = customer_query.filter(
            or_(
                TaiKhoanSaaS.username.ilike(f'%{search}%'),
                TaiKhoanSaaS.so_dien_thoai.ilike(f'%{search}%')
            )
        )

    # ==========================
    # 2. QUERY ADMIN NYSAAS
    # ==========================

    admin_query = AdminNYSaaS.query

    if search:
        admin_query = admin_query.filter(
            AdminNYSaaS.username.ilike(f'%{search}%')
        )

    # ==========================
    # 3. ĐẾM SỐ LƯỢNG
    # ==========================

    total_customers = customer_query.count()
    total_admins = admin_query.count()
    total_accounts = total_customers + total_admins

    # ==========================
    # 4. LẤY DỮ LIỆU THEO TAB
    # ==========================

    accounts = []

    if current_tab in ['ALL', 'CUSTOMER']:

        customers = customer_query.all()

        for tk in customers:
            accounts.append(SimpleNamespace(
                id=tk.id,
                username=tk.username,
                ho_ten=tk.ho_ten,
                email=tk.email,
                so_dien_thoai=tk.so_dien_thoai,
                trang_thai=tk.trang_thai,
                created_at=tk.created_at,
                loai='CUSTOMER'
            ))

    if current_tab in ['ALL', 'ADMIN']:

        admins = admin_query.all()

        for tk in admins:
            accounts.append(SimpleNamespace(
                id=tk.id,
                username=tk.username,
                ho_ten=tk.ho_ten,
                email=tk.email,
                so_dien_thoai=None,
                trang_thai=tk.trang_thai,
                created_at=tk.created_at,
                loai='ADMIN'
            ))

    # ==========================
    # 5. SẮP XẾP
    # ==========================

    accounts.sort(
        key=lambda x: x.created_at,
        reverse=True
    )

    # ==========================
    # 6. PHÂN TRANG
    # ==========================

    if current_tab == 'CUSTOMER':
        total = total_customers

    elif current_tab == 'ADMIN':
        total = total_admins

    else:
        total = total_accounts

    total_pages = (total + per_page - 1) // per_page

    # Đảm bảo page hợp lệ
    total_pages = max(total_pages, 1)
    page = max(1, min(page, total_pages))

    start = (page - 1) * per_page
    end = start + per_page

    accounts_paginated = accounts[start:end]

    # ==========================
    # 7. THÔNG TIN PHÂN TRANG
    # ==========================

    pagination = SimpleNamespace(
        page=page,
        per_page=per_page,
        pages=total_pages,
        total=total,
        has_prev=page > 1,
        has_next=page < total_pages,
        prev_num=page - 1 if page > 1 else 1,
        next_num=page + 1 if page < total_pages else total_pages
    )

    page_numbers = range(1, total_pages + 1)

    # ĐẾM SỐ GIAO DỊCH ĐANG CHỜ XỬ LÝ
    pending_payments = (
        ThanhToan.query
        .filter(
            ThanhToan.trang_thai == "PENDING"
        )
        .count()
    )

    return render_template(
        'saas/platform_admin/admin_account_management.html',
        accounts=accounts_paginated,
        pagination=pagination,
        page_numbers=page_numbers,
        current_tab=current_tab,
        search=search,
        total_accounts=total_accounts,
        total_customers=total_customers,
        total_admins=total_admins,
        pending_payments=pending_payments
    )

@platform_admin_bp.route('/admin-account-management/add', methods=['POST'])
@platform_required
def them_admin_nysaas():

    # 1. Lấy dữ liệu từ form
    username = request.form.get('username', '').strip()
    password = request.form.get('password', '')
    confirm_password = request.form.get('confirm_password', '')
    ho_ten = request.form.get('ho_ten', '').strip()
    email = request.form.get('email', '').strip().lower()
    trang_thai = request.form.get('trang_thai', 'ACTIVE').strip()

    redirect_url = url_for(
        'platform_admin.quan_ly_tai_khoan',
        tab='ADMIN'
    )

    # 2. Kiểm tra các trường bắt buộc
    if not username or not password or not confirm_password or not ho_ten or not email:
        flash('Vui lòng nhập đầy đủ thông tin!', 'danger')
        return redirect(redirect_url)

    # 3. Kiểm tra Username
    username_pattern = r'^[A-Za-z0-9]+$'

    if not re.fullmatch(username_pattern, username):
        flash(
            'Tên đăng nhập chỉ được chứa chữ cái và chữ số, '
            'không chứa khoảng trắng hoặc ký tự đặc biệt!',
            'danger'
        )
        return redirect(redirect_url)

    if len(username) > 100:
        flash('Tên đăng nhập không được vượt quá 100 ký tự!', 'danger')
        return redirect(redirect_url)

    # 4. Kiểm tra Username trùng
    admin_username = AdminNYSaaS.query.filter_by(
        username=username
    ).first()

    if admin_username:
        flash('Tên đăng nhập này đã được sử dụng!', 'danger')
        return redirect(redirect_url)

    # 5. Kiểm tra Họ tên
    if len(ho_ten) > 150:
        flash('Họ tên không được vượt quá 150 ký tự!', 'danger')
        return redirect(redirect_url)

    # 6. Kiểm tra Email
    email_pattern = (
        r'^[a-zA-Z0-9._%+-]+'
        r'@[a-zA-Z0-9.-]+'
        r'\.[a-zA-Z]{2,}$'
    )

    if not re.fullmatch(email_pattern, email):
        flash('Email không đúng định dạng!', 'danger')
        return redirect(redirect_url)

    if len(email) > 150:
        flash('Email không được vượt quá 150 ký tự!', 'danger')
        return redirect(redirect_url)

    # 7. Kiểm tra Email trùng
    admin_email = AdminNYSaaS.query.filter_by(
        email=email
    ).first()

    if admin_email:
        flash('Email này đã được sử dụng!', 'danger')
        return redirect(redirect_url)

    # 8. Kiểm tra mật khẩu
    password_pattern = (
        r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)'
        r'(?=.*[@$!%*?&])'
        r'[A-Za-z\d@$!%*?&]{8,}$'
    )

    if not re.fullmatch(password_pattern, password):
        flash(
            'Mật khẩu phải có ít nhất 8 ký tự, gồm chữ hoa, '
            'chữ thường, số và ký tự đặc biệt (@$!%*?&)!',
            'danger'
        )
        return redirect(redirect_url)

    # 9. Kiểm tra xác nhận mật khẩu
    if password != confirm_password:
        flash('Mật khẩu nhập lại không khớp!', 'danger')
        return redirect(redirect_url)

    # 10. Kiểm tra trạng thái
    if trang_thai not in ['ACTIVE', 'LOCKED']:
        flash('Trạng thái tài khoản không hợp lệ!', 'danger')
        return redirect(redirect_url)

    # 11. Tạo tài khoản Admin
    try:
        admin = AdminNYSaaS(
            username=username,
            password=generate_password_hash(password),
            ho_ten=ho_ten,
            email=email,
            trang_thai=trang_thai
        )

        db.session.add(admin)
        db.session.commit()

        flash('Thêm tài khoản Admin thành công!', 'success')

    except Exception as e:
        db.session.rollback()
        print('Lỗi thêm Admin NYSaaS:', e)

        flash(
            'Không thể thêm tài khoản Admin. Vui lòng thử lại!',
            'danger'
        )

    return redirect(redirect_url)

@platform_admin_bp.route(
    '/admin-account-management/<string:loai>/<int:id>/edit',
    methods=['POST']
)
@platform_required
def sua_tai_khoan(loai, id):

    # 1. Xác định loại tài khoản
    if loai == 'CUSTOMER':
        tai_khoan = TaiKhoanSaaS.query.get_or_404(id)
        Model = TaiKhoanSaaS

    elif loai == 'ADMIN':
        tai_khoan = AdminNYSaaS.query.get_or_404(id)
        Model = AdminNYSaaS

    else:
        flash('Loại tài khoản không hợp lệ!', 'danger')
        return redirect(url_for('platform_admin.quan_ly_tai_khoan'))

    redirect_url = url_for(
        'platform_admin.quan_ly_tai_khoan',
        tab=loai
    )

    # 2. Lấy dữ liệu từ form
    username = request.form.get('username', '').strip()
    ho_ten = request.form.get('ho_ten', '').strip()
    email = request.form.get('email', '').strip().lower()

    mat_khau_moi = request.form.get('mat_khau_moi', '')
    xac_nhan_mat_khau = request.form.get('xac_nhan_mat_khau', '')

    trang_thai = request.form.get('trang_thai', '').strip()

    so_dien_thoai = request.form.get(
        'so_dien_thoai', ''
    ).strip()

    # 3. Kiểm tra các trường bắt buộc
    if not username or not ho_ten or not email:
        flash('Vui lòng nhập đầy đủ Username, Họ tên và Email!', 'danger')
        return redirect(redirect_url)

    # 4. Kiểm tra Username
    username_pattern = r'^[A-Za-z0-9]+$'

    if not re.fullmatch(username_pattern, username):
        flash(
            'Tên đăng nhập chỉ được chứa chữ cái và chữ số, '
            'không chứa khoảng trắng hoặc ký tự đặc biệt!',
            'danger'
        )
        return redirect(redirect_url)

    if len(username) > 100:
        flash('Tên đăng nhập không được vượt quá 100 ký tự!', 'danger')
        return redirect(redirect_url)

    # 5. Kiểm tra Username trùng
    username_exists = Model.query.filter(
        Model.username == username,
        Model.id != id
    ).first()

    if username_exists:
        flash('Tên đăng nhập này đã được sử dụng!', 'danger')
        return redirect(redirect_url)

    # 6. Kiểm tra Họ tên
    if len(ho_ten) > 150:
        flash('Họ tên không được vượt quá 150 ký tự!', 'danger')
        return redirect(redirect_url)

    # 7. Kiểm tra Email
    email_pattern = (
        r'^[a-zA-Z0-9._%+-]+'
        r'@[a-zA-Z0-9.-]+'
        r'\.[a-zA-Z]{2,}$'
    )

    if not re.fullmatch(email_pattern, email):
        flash('Email không đúng định dạng!', 'danger')
        return redirect(redirect_url)

    if len(email) > 150:
        flash('Email không được vượt quá 150 ký tự!', 'danger')
        return redirect(redirect_url)

    # 8. Kiểm tra Email trùng
    email_exists = Model.query.filter(
        Model.email == email,
        Model.id != id
    ).first()

    if email_exists:
        flash('Email này đã được sử dụng!', 'danger')
        return redirect(redirect_url)

    # 9. Kiểm tra số điện thoại (chỉ khách hàng)
    if loai == 'CUSTOMER' and so_dien_thoai:

        phone_pattern = r'^0\d{9}$'

        if not re.fullmatch(phone_pattern, so_dien_thoai):
            flash(
                'Số điện thoại phải bắt đầu bằng 0 '
                'và có đúng 10 chữ số!',
                'danger'
            )
            return redirect(redirect_url)

        phone_exists = TaiKhoanSaaS.query.filter(
            TaiKhoanSaaS.so_dien_thoai == so_dien_thoai,
            TaiKhoanSaaS.id != id
        ).first()

        if phone_exists:
            flash('Số điện thoại này đã được sử dụng!', 'danger')
            return redirect(redirect_url)

    # 10. Kiểm tra mật khẩu mới
    # Nếu cả hai ô trống thì giữ nguyên mật khẩu cũ
    if mat_khau_moi or xac_nhan_mat_khau:

        if not mat_khau_moi or not xac_nhan_mat_khau:
            flash(
                'Vui lòng nhập đầy đủ mật khẩu mới '
                'và xác nhận mật khẩu!',
                'danger'
            )
            return redirect(redirect_url)

        password_pattern = (
            r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)'
            r'(?=.*[@$!%*?&])'
            r'[A-Za-z\d@$!%*?&]{8,}$'
        )

        if not re.fullmatch(password_pattern, mat_khau_moi):
            flash(
                'Mật khẩu phải có ít nhất 8 ký tự, gồm chữ hoa, '
                'chữ thường, số và ký tự đặc biệt (@$!%*?&)!',
                'danger'
            )
            return redirect(redirect_url)

        if mat_khau_moi != xac_nhan_mat_khau:
            flash('Mật khẩu mới và xác nhận mật khẩu không khớp!', 'danger')
            return redirect(redirect_url)

    # 11. Kiểm tra trạng thái
    if trang_thai not in ['ACTIVE', 'LOCKED']:
        flash('Trạng thái tài khoản không hợp lệ!', 'danger')
        return redirect(redirect_url)

    # 12. Cập nhật tài khoản
    try:
        tai_khoan.username = username
        tai_khoan.ho_ten = ho_ten
        tai_khoan.email = email
        tai_khoan.trang_thai = trang_thai

        # Chỉ đổi mật khẩu khi nhập mật khẩu mới
        if mat_khau_moi:
            tai_khoan.password = generate_password_hash(
                mat_khau_moi
            )

        # Chỉ cập nhật số điện thoại cho khách hàng
        if loai == 'CUSTOMER':
            tai_khoan.so_dien_thoai = so_dien_thoai or None

        db.session.commit()

        if loai == 'CUSTOMER':
            flash(
                'Cập nhật tài khoản khách hàng thành công!',
                'success'
            )
        else:
            flash(
                'Cập nhật tài khoản Admin thành công!',
                'success'
            )

    except Exception as e:
        db.session.rollback()
        print('Lỗi sửa tài khoản:', e)

        flash(
            'Có lỗi xảy ra khi cập nhật tài khoản. Vui lòng thử lại!',
            'danger'
        )

    return redirect(redirect_url)

# Lưu ý:
# - nysaas_bp dành cho các route của chủ tài khoản SaaS (Khu vực 2).
# - platform_admin_bp chứa các route Platform Admin (Khu vực 4) ở phía trên.
# - Hai Blueprint dùng session key riêng; không dùng chung Flask-Login của User cửa hàng.
