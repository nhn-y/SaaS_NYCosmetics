import re
import uuid
import pandas as pd
import cloudinary.uploader

from datetime import datetime, date, timedelta
from decimal import Decimal
from flask import current_app, g
from flask_login import current_user
from sqlalchemy import func, or_, and_
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

from nycosmetics import db
from nycosmetics import s3, S3_BUCKET_NAME
from nycosmetics.models import (
    AdminNYSaaS, TaiKhoanSaaS, CuaHang, CauHinhGiaoDien, GoiDichVu,
    DangKyDichVu, ThanhToan, User, UserRole, KhachHang, NhanVien, Admin,
    DanhMuc, ThuongHieu, SanPham, NhaCungCap, NhapKho, ChiTietNhapKho,
    XuatKho, ChiTietXuatKho, DonHang, ChiTietDonHang, HanhVi,
)

def get_current_store_id(required=True):
    """Lay tenant tu request da resolve slug; fallback user dang nhap."""
    request_store_id = getattr(g, 'cua_hang_id', None)
    if request_store_id is not None:
        return int(request_store_id)
    if not getattr(current_user, 'is_authenticated', False):
        if required:
            raise PermissionError('Ban chua dang nhap tai khoan cua hang.')
        return None
    store_id = getattr(current_user, 'cua_hang_id', None)
    if not store_id and required:
        raise PermissionError('Tai khoan hien tai khong thuoc cua hang.')
    return store_id


def _sid(cua_hang_id=None):
    sid = cua_hang_id if cua_hang_id is not None else get_current_store_id()
    if sid is None:
        raise ValueError('Thieu cua_hang_id.')
    return int(sid)


def _clean(value):
    return value.strip() if isinstance(value, str) else value


def _commit(obj=None):
    try:
        if obj is not None:
            db.session.add(obj)
        db.session.commit()
        return obj if obj is not None else True
    except Exception:
        db.session.rollback()
        raise


def _next_code(model, column, prefix, width, cua_hang_id=None, tenant_scoped=True):
    q = model.query
    if tenant_scoped and hasattr(model, 'cua_hang_id'):
        q = q.filter(model.cua_hang_id == _sid(cua_hang_id))
    values = q.with_entities(column).all()
    nums = []
    for (value,) in values:
        if value and str(value).startswith(prefix):
            match = re.search(r'(\d+)$', str(value))
            if match:
                nums.append(int(match.group(1)))
    return f'{prefix}{(max(nums, default=0) + 1):0{width}d}'


def _date_filter(column, start_date=None, end_date=None):
    filters = []
    if start_date is not None:
        filters.append(func.date(column) >= start_date)
    if end_date is not None:
        filters.append(func.date(column) <= end_date)
    return filters


def _tenant_query(model, cua_hang_id=None):
    return model.query.filter(model.cua_hang_id == _sid(cua_hang_id))


# ---------------------------------------------------------------------------
# SaaS PLATFORM: AdminNYSaaS, TaiKhoanSaaS, CuaHang, giao dien, goi, subscription
# ---------------------------------------------------------------------------
def auth_admin_nysaas(username, password):
    obj = AdminNYSaaS.query.filter_by(username=_clean(username)).first()
    return obj if obj and obj.trang_thai == 'ACTIVE' and check_password_hash(obj.password, password or '') else None


def auth_saas_account(username, password):
    obj = TaiKhoanSaaS.query.filter_by(username=_clean(username)).first()
    return obj if obj and obj.trang_thai == 'ACTIVE' and check_password_hash(obj.password, password or '') else None


def get_saas_account_by_id(account_id):
    return db.session.get(TaiKhoanSaaS, account_id)


def get_saas_account_by_email(email):
    return TaiKhoanSaaS.query.filter(func.lower(TaiKhoanSaaS.email) == (_clean(email) or '').lower()).first()


def create_saas_account(username, password, ho_ten, email, so_dien_thoai=None, trang_thai='PENDING'):
    if TaiKhoanSaaS.query.filter(or_(TaiKhoanSaaS.username == _clean(username), TaiKhoanSaaS.email == _clean(email))).first():
        return None
    obj = TaiKhoanSaaS(username=_clean(username), password=generate_password_hash(password),
                       ho_ten=_clean(ho_ten), email=_clean(email), so_dien_thoai=_clean(so_dien_thoai), trang_thai=trang_thai)
    return _commit(obj)


def update_saas_account(account_id, **fields):
    obj = db.session.get(TaiKhoanSaaS, account_id)
    if not obj:
        return None
    allowed = {'ho_ten', 'email', 'so_dien_thoai', 'trang_thai', 'email_da_xac_thuc'}
    for key, value in fields.items():
        if key in allowed:
            setattr(obj, key, _clean(value))
    if fields.get('password'):
        obj.password = generate_password_hash(fields['password'])
    _commit()
    return obj


def load_saas_accounts(keyword='', status=None, page=1, page_size=10):
    q = TaiKhoanSaaS.query
    if keyword:
        like = f'%{_clean(keyword)}%'
        q = q.filter(or_(TaiKhoanSaaS.username.ilike(like), TaiKhoanSaaS.ho_ten.ilike(like), TaiKhoanSaaS.email.ilike(like)))
    if status:
        q = q.filter(TaiKhoanSaaS.trang_thai == status)
    return q.order_by(TaiKhoanSaaS.created_at.desc()).paginate(page=page, per_page=page_size, error_out=False)

def create_store(tai_khoan_saas_id, ten_cua_hang, slug, email=None, so_dien_thoai=None, dia_chi=None, trang_thai='PENDING'):
    if not db.session.get(TaiKhoanSaaS, tai_khoan_saas_id) or CuaHang.query.filter_by(slug=_clean(slug)).first():
        return None
    obj = CuaHang(tai_khoan_saas_id=tai_khoan_saas_id, ten_cua_hang=_clean(ten_cua_hang), slug=_clean(slug).lower(),
                  email=_clean(email), so_dien_thoai=_clean(so_dien_thoai), dia_chi=_clean(dia_chi), trang_thai=trang_thai)
    return _commit(obj)

def get_store_by_id(cua_hang_id):
    return db.session.get(CuaHang, cua_hang_id)

def get_store_by_slug(slug):
    return CuaHang.query.filter_by(slug=_clean(slug).lower()).first()

def load_stores_by_saas_account(account_id, status=None):
    q = CuaHang.query.filter_by(tai_khoan_saas_id=account_id)
    if status:
        q = q.filter(CuaHang.trang_thai == status)
    return q.order_by(CuaHang.created_at.desc()).all()

def update_store(cua_hang_id, **fields):
    obj = get_store_by_id(cua_hang_id)
    if not obj:
        return None
    allowed = {'ten_cua_hang', 'email', 'so_dien_thoai', 'dia_chi', 'trang_thai'}
    for key, value in fields.items():
        if key in allowed:
            setattr(obj, key, _clean(value))
    _commit()
    return obj

def get_store_theme(cua_hang_id=None):
    return CauHinhGiaoDien.query.filter_by(cua_hang_id=_sid(cua_hang_id)).first()

def save_store_theme(cua_hang_id=None, **fields):
    sid = _sid(cua_hang_id)
    obj = CauHinhGiaoDien.query.filter_by(cua_hang_id=sid).first()
    if obj is None:
        obj = CauHinhGiaoDien(cua_hang_id=sid)
    allowed = {'ten_thuong_hieu', 'logo', 'favicon', 'mau_chu_dao', 'mau_phu', 'font_chu', 'banner', 'mo_ta'}
    for key, value in fields.items():
        if key in allowed:
            setattr(obj, key, value)
    return _commit(obj)


def load_service_plans(active_only=True):
    q = GoiDichVu.query
    if active_only:
        q = q.filter_by(trang_thai='ACTIVE')
    return q.order_by(GoiDichVu.gia.asc()).all()


def get_service_plan(plan_id, active_only=False):
    q = GoiDichVu.query.filter_by(id=plan_id)
    if active_only:
        q = q.filter_by(trang_thai='ACTIVE')
    return q.first()


def create_service_plan(ten_goi, gia, thoi_han_ngay, **fields):
    obj = GoiDichVu(ten_goi=_clean(ten_goi), gia=gia, thoi_han_ngay=thoi_han_ngay,
                    mo_ta=fields.get('mo_ta'), gioi_han_nhan_vien=fields.get('gioi_han_nhan_vien'),
                    gioi_han_san_pham=fields.get('gioi_han_san_pham'), gioi_han_cua_hang=fields.get('gioi_han_cua_hang'),
                    trang_thai=fields.get('trang_thai', 'ACTIVE'))
    return _commit(obj)


def update_service_plan(plan_id, **fields):
    obj = db.session.get(GoiDichVu, plan_id)
    if not obj:
        return None
    allowed = {'ten_goi', 'mo_ta', 'gia', 'thoi_han_ngay', 'gioi_han_nhan_vien', 'gioi_han_san_pham', 'gioi_han_cua_hang', 'trang_thai'}
    for key, value in fields.items():
        if key in allowed:
            setattr(obj, key, value)
    _commit()
    return obj


def create_subscription(cua_hang_id, goi_dich_vu_id, chu_ky='MONTHLY', gia=None, dang_ky_truoc_id=None):
    store = get_store_by_id(cua_hang_id)
    plan = get_service_plan(goi_dich_vu_id, active_only=True)
    if not store or not plan:
        return None
    obj = DangKyDichVu(cua_hang_id=cua_hang_id, goi_dich_vu_id=goi_dich_vu_id,
                       chu_ky=chu_ky, gia_tai_thoi_diem_dang_ky=gia if gia is not None else plan.gia,
                       dang_ky_truoc_id=dang_ky_truoc_id, trang_thai='PENDING')
    return _commit(obj)


def get_subscription_by_id(subscription_id, cua_hang_id=None):
    q = DangKyDichVu.query.filter_by(id=subscription_id)
    if cua_hang_id is not None:
        q = q.filter_by(cua_hang_id=cua_hang_id)
    return q.first()


def get_current_subscription(cua_hang_id=None):
    return DangKyDichVu.query.filter_by(cua_hang_id=_sid(cua_hang_id), trang_thai='ACTIVE').order_by(DangKyDichVu.ngay_ket_thuc.desc()).first()


def load_store_subscriptions(cua_hang_id=None):
    return DangKyDichVu.query.filter_by(cua_hang_id=_sid(cua_hang_id)).order_by(DangKyDichVu.created_at.desc()).all()


def activate_subscription(subscription_id, start_at=None, cua_hang_id=None):

    obj = get_subscription_by_id(
        subscription_id,
        cua_hang_id
    )

    if not obj or obj.trang_thai != "PENDING":
        return None

    if not obj.cua_hang_id:
        return None

    start_at = start_at or datetime.utcnow()

    # Kết thúc gói cũ của đúng cửa hàng
    old_subscriptions = DangKyDichVu.query.filter_by(
        cua_hang_id=obj.cua_hang_id,
        trang_thai="ACTIVE"
    ).with_for_update().all()

    for previous in old_subscriptions:
        previous.trang_thai = "EXPIRED"
        previous.ly_do_ket_thuc = (
            "Chuyển sang gói dịch vụ mới sau khi thanh toán thành công"
        )
        previous.ngay_ket_thuc = start_at

    # Kích hoạt gói mới
    obj.ngay_bat_dau = start_at

    obj.ngay_ket_thuc = start_at + timedelta(
        days=obj.thoi_han_ngay_tai_thoi_diem_dang_ky
    )

    obj.trang_thai = "ACTIVE"

    # Cập nhật cửa hàng hiện tại, không tạo cửa hàng mới
    store = CuaHang.query.filter_by(
        id=obj.cua_hang_id,
        tai_khoan_saas_id=obj.tai_khoan_saas_id
    ).first()

    if not store:
        raise ValueError("Không tìm thấy cửa hàng thuộc tài khoản SaaS.")

    store.trang_thai = "ACTIVE"

    db.session.commit()

    return obj

def create_payment(dang_ky_id, ma_giao_dich, so_tien, phuong_thuc, **fields):
    subscription = get_subscription_by_id(dang_ky_id)
    if not subscription:
        return None
    obj = ThanhToan(dang_ky_id=dang_ky_id, ma_giao_dich=_clean(ma_giao_dich), so_tien=so_tien,
                    phuong_thuc=_clean(phuong_thuc), don_vi_tien_te=fields.get('don_vi_tien_te', 'VND'),
                    trang_thai=fields.get('trang_thai', 'PENDING'),
                    ma_giao_dich_cong_thanh_toan=fields.get('ma_giao_dich_cong_thanh_toan'),
                    du_lieu_cong_thanh_toan=fields.get('du_lieu_cong_thanh_toan'))
    return _commit(obj)


def update_payment_status(payment_id, status, gateway_data=None, gateway_transaction_id=None):
    obj = db.session.get(ThanhToan, payment_id)
    if not obj:
        return None
    obj.trang_thai = status
    obj.du_lieu_cong_thanh_toan = gateway_data
    if gateway_transaction_id:
        obj.ma_giao_dich_cong_thanh_toan = gateway_transaction_id
    if status == 'SUCCESS':
        obj.ngay_thanh_toan = datetime.utcnow()
        activate_subscription(obj.dang_ky_id)
    else:
        db.session.commit()
    return obj


def load_payments(dang_ky_id=None, status=None):
    q = ThanhToan.query
    if dang_ky_id:
        q = q.filter_by(dang_ky_id=dang_ky_id)
    if status:
        q = q.filter_by(trang_thai=status)
    return q.order_by(ThanhToan.created_at.desc()).all()


# ---------------------------------------------------------------------------
# Danh muc / thuong hieu / san pham
# ---------------------------------------------------------------------------
def load_categories(cua_hang_id=None, active_only=True):
    q = _tenant_query(DanhMuc, cua_hang_id)
    return (q.filter_by(trangThai=True) if active_only else q).order_by(DanhMuc.tenDanhMuc.asc()).all()

def get_category_by_id(cate_id, cua_hang_id=None):
    q = _tenant_query(DanhMuc, cua_hang_id)
    return q.filter(or_(DanhMuc.id == cate_id, DanhMuc.maDanhMuc == str(cate_id))).first()

def load_brands(cua_hang_id=None, active_only=True):
    q = _tenant_query(ThuongHieu, cua_hang_id)
    return (q.filter_by(trangThai=True) if active_only else q).order_by(ThuongHieu.tenThuongHieu.asc()).all()

def get_brand_by_id(brand_id, cua_hang_id=None):
    q = _tenant_query(ThuongHieu, cua_hang_id)
    return q.filter(or_(ThuongHieu.id == brand_id, ThuongHieu.maThuongHieu == str(brand_id))).first()

def generate_product_code(cua_hang_id=None):
    return _next_code(SanPham, SanPham.maSanPham, 'SP', 6, cua_hang_id)

def generate_category_code(cua_hang_id=None):
    return _next_code(DanhMuc, DanhMuc.maDanhMuc, 'DM', 6, cua_hang_id)

def create_category(tenDanhMuc, cua_hang_id=None, moTa=None):
    sid = _sid(cua_hang_id)
    obj = DanhMuc(cua_hang_id=sid, maDanhMuc=generate_category_code(sid), tenDanhMuc=_clean(tenDanhMuc), moTa=moTa, trangThai=True)
    return _commit(obj)

def generate_brand_code(cua_hang_id=None):
    return _next_code(ThuongHieu, ThuongHieu.maThuongHieu, 'TH', 6, cua_hang_id)

def create_brand(tenThuongHieu, cua_hang_id=None, quocGia=None, logo=None, moTa=None):
    sid = _sid(cua_hang_id)
    obj = ThuongHieu(cua_hang_id=sid, maThuongHieu=generate_brand_code(sid), tenThuongHieu=_clean(tenThuongHieu),
                     quocGia=quocGia, logo=logo, moTa=moTa, trangThai=True)
    return _commit(obj)

def get_product_by_id(ma_san_pham, cua_hang_id=None):
    q = _tenant_query(SanPham, cua_hang_id)
    return q.filter(or_(SanPham.id == ma_san_pham, SanPham.maSanPham == str(ma_san_pham))).first()

def get_active_product_by_id(ma_san_pham, cua_hang_id=None):
    q = _tenant_query(SanPham, cua_hang_id).filter_by(trangThai=True)
    return q.filter(or_(SanPham.id == ma_san_pham, SanPham.maSanPham == str(ma_san_pham))).first()

def get_active_product_by_name(product_name, cua_hang_id=None):
    return _tenant_query(SanPham, cua_hang_id).filter_by(tenSanPham=_clean(product_name), trangThai=True).first()

def load_products(cate_id=None, brand_id=None, kw=None, page=1, page_size=8, stock_status='TatCa', active_only=False, cua_hang_id=None):
    q = _tenant_query(SanPham, cua_hang_id)
    if active_only:
        q = q.filter(SanPham.trangThai.is_(True))
    if cate_id not in (None, 'None', '0', ''):
        cate = get_category_by_id(cate_id, cua_hang_id)
        q = q.filter(SanPham.danhMuc_id == (cate.id if cate else -1))
    if brand_id not in (None, 'None', '0', ''):
        brand = get_brand_by_id(brand_id, cua_hang_id)
        q = q.filter(SanPham.thuongHieu_id == (brand.id if brand else -1))
    if kw:
        q = q.filter(SanPham.tenSanPham.ilike(f'%{_clean(kw)}%'))
    if stock_status == 'DuoiTonToiThieu':
        q = q.filter(SanPham.soLuong <= SanPham.tonToiThieu)
    q = q.order_by(SanPham.id.desc())
    if page:
        q = q.offset((max(int(page), 1) - 1) * page_size).limit(page_size)
    return q.all()

def count_product(cate_id=None, brand_id=None, kw=None, stock_status='TatCa', active_only=False, cua_hang_id=None):
    q = _tenant_query(SanPham, cua_hang_id)
    if active_only:
        q = q.filter(SanPham.trangThai.is_(True))
    if cate_id not in (None, 'None', '0', ''):
        cate = get_category_by_id(cate_id, cua_hang_id)
        q = q.filter(SanPham.danhMuc_id == (cate.id if cate else -1))
    if brand_id not in (None, 'None', '0', ''):
        brand = get_brand_by_id(brand_id, cua_hang_id)
        q = q.filter(SanPham.thuongHieu_id == (brand.id if brand else -1))
    if kw:
        q = q.filter(SanPham.tenSanPham.ilike(f'%{_clean(kw)}%'))
    if stock_status == 'DuoiTonToiThieu':
        q = q.filter(SanPham.soLuong <= SanPham.tonToiThieu)
    return q.count()


def get_product_by_name(product_name, cua_hang_id=None):
    return _tenant_query(SanPham, cua_hang_id).filter_by(tenSanPham=_clean(product_name)).first()


def create_product(cua_hang_id=None, **data):
    sid = _sid(cua_hang_id)
    required = ('tenSanPham', 'danhMuc_id', 'thuongHieu_id', 'giaBan')
    if any(data.get(k) is None for k in required):
        raise ValueError('Thieu tenSanPham, danhMuc_id, thuongHieu_id hoac giaBan.')
    category = _tenant_query(DanhMuc, sid).filter_by(id=data['danhMuc_id']).first()
    brand = _tenant_query(ThuongHieu, sid).filter_by(id=data['thuongHieu_id']).first()
    if not category or not brand:
        raise ValueError('Danh muc/thuong hieu khong thuoc cua hang nay.')
    allowed = {'tenSanPham', 'danhMuc_id', 'thuongHieu_id', 'giaBan', 'giaNhap', 'soLuong', 'tonToiThieu', 'hinhAnh', 'moTa', 'thanhPhan', 'congDung', 'trangThai'}
    values = {k: v for k, v in data.items() if k in allowed}
    values.update(cua_hang_id=sid, maSanPham=data.get('maSanPham') or generate_product_code(sid))
    return _commit(SanPham(**values))


def upload_image(file, ma_file, cua_hang_id):
    if not file or not getattr(file, "filename", ""):
        return None

    filename = secure_filename(file.filename)

    if "." not in filename:
        raise ValueError("File ảnh không hợp lệ!")

    ext = filename.rsplit(".", 1)[-1].lower()

    if ext not in {"jpg", "jpeg", "png", "webp"}:
        raise ValueError(
            "Chỉ chấp nhận ảnh JPG, JPEG, PNG hoặc WEBP!"
        )

    content_type = {
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "webp": "image/webp"
    }[ext]

    # Tạo tên file duy nhất
    unique_name = uuid.uuid4().hex

    # Tất cả ảnh của cửa hàng nằm chung một thư mục
    object_key = (
        f"stores/{cua_hang_id}/"
        f"{ma_file}_{unique_name}.{ext}"
    )

    file.seek(0)

    s3.upload_fileobj(
        file,
        S3_BUCKET_NAME,
        object_key,
        ExtraArgs={
            "ContentType": content_type
        }
    )

    return object_key

def get_s3_image_url(object_key):
    if not object_key:
        return None

    return s3.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": S3_BUCKET_NAME,
            "Key": object_key
        },
        ExpiresIn=3600
    )

def delete_s3_image(object_key):
    if not object_key:
        return

    s3.delete_object(
        Bucket=S3_BUCKET_NAME,
        Key=object_key
    )

# ---------------------------------------------------------------------------
# User / authentication / accounts in one store
# ---------------------------------------------------------------------------
def get_user_by_id(user_id, cua_hang_id=None):
    try:
        return _tenant_query(User, cua_hang_id).filter_by(id=int(user_id)).first()
    except (ValueError, TypeError):
        return None

def get_user_by_userid(user_id, cua_hang_id=None):
    # Không truy cập current_user tại đây vì Flask-Login
    # đang gọi chính hàm này để tải current_user.
    if cua_hang_id is None:
        cua_hang_id = getattr(g, 'cua_hang_id', None)

    # Không có tenant thì không tải tài khoản User cửa hàng.
    if cua_hang_id is None:
        return None

    return get_user_by_id(user_id, cua_hang_id)

def check_username_exists(username, cua_hang_id=None):
    return _tenant_query(User, cua_hang_id).filter_by(username=_clean(username)).first() is not None


def check_phone_exists(dienThoai, cua_hang_id=None):
    return _tenant_query(User, cua_hang_id).filter_by(dienThoai=_clean(dienThoai)).first() is not None


def check_email_exists(email, cua_hang_id=None):
    return _tenant_query(User, cua_hang_id).filter(func.lower(User.email) == (_clean(email) or '').lower()).first() is not None


def auth_user(role, username, password, cua_hang_id=None):
    try:
        role = int(role)
    except (ValueError, TypeError):
        return None
    user = _tenant_query(User, cua_hang_id).filter_by(userRole=role, username=_clean(username)).first()
    return user if user and check_password_hash(user.password, password or '') else None


def generate_customer_code(cua_hang_id=None):
    return _next_code(KhachHang, KhachHang.maKhachHang, 'KH', 6, tenant_scoped=False)


def add_user(name, username, password, email=None, dienThoai=None, avatar=None, gioiTinh=None, ngaySinh=None, diaChi=None, cua_hang_id=None):
    sid = _sid(cua_hang_id)
    if check_username_exists(username, sid) or (email and check_email_exists(email, sid)) or (dienThoai and check_phone_exists(dienThoai, sid)):
        return None
    obj = KhachHang(cua_hang_id=sid, name=_clean(name), username=_clean(username), password=generate_password_hash(password),
                    email=_clean(email), dienThoai=_clean(dienThoai), avatar=avatar, gioiTinh=_clean(gioiTinh),
                    ngaySinh=ngaySinh, diaChi=_clean(diaChi), maKhachHang=generate_customer_code(sid),
                    userRole=UserRole.KHACH_HANG, ngayDangKy=datetime.utcnow(), trangThai=True)
    return _commit(obj)


def get_user(username, email, cua_hang_id=None):
    return _tenant_query(User, cua_hang_id).filter(User.username == _clean(username), User.email == _clean(email)).first()


def get_customer_by_phone(dienThoai, cua_hang_id=None):
    return _tenant_query(KhachHang, cua_hang_id).filter_by(dienThoai=_clean(dienThoai)).first()


def get_customer_by_code(ma_khach_hang, cua_hang_id=None):
    return _tenant_query(KhachHang, cua_hang_id).filter_by(maKhachHang=_clean(ma_khach_hang)).first()


def get_user_by_email(email, cua_hang_id=None):
    return _tenant_query(User, cua_hang_id).filter(func.lower(User.email) == (_clean(email) or '').lower()).first()


def update_password(email, new_password, cua_hang_id=None):
    user = get_user_by_email(email, cua_hang_id)
    if not user:
        return False
    user.password = generate_password_hash(new_password)
    _commit()
    return True


def generate_admin_code(cua_hang_id=None):
    return _next_code(Admin, Admin.maAdmin, 'AD', 6, tenant_scoped=False)


def generate_employee_code(cua_hang_id=None):
    return _next_code(NhanVien, NhanVien.maNhanVien, 'NV', 6, tenant_scoped=False)


def add_admin(name, username, password, email, dienThoai, maAdmin=None, cua_hang_id=None):
    sid = _sid(cua_hang_id)
    if check_username_exists(username, sid) or (email and check_email_exists(email, sid)) or (dienThoai and check_phone_exists(dienThoai, sid)):
        return False, 'Username, email hoac so dien thoai da ton tai trong cua hang!'
    obj = Admin(cua_hang_id=sid, name=_clean(name), username=_clean(username), password=generate_password_hash(password),
                userRole=UserRole.ADMIN, email=_clean(email), dienThoai=_clean(dienThoai), maAdmin=maAdmin or generate_admin_code(sid))
    try:
        _commit(obj)
        return True, 'Tao tai khoan Admin thanh cong!'
    except Exception as exc:
        return False, str(exc)


def add_nhan_vien(name, username, password, email, dienThoai, maNhanVien=None, cua_hang_id=None, chucVu='Nhan vien', ngayVaoLam=None):
    sid = _sid(cua_hang_id)
    if check_username_exists(username, sid) or (email and check_email_exists(email, sid)) or (dienThoai and check_phone_exists(dienThoai, sid)):
        return False, 'Username, email hoac so dien thoai da ton tai trong cua hang!'
    obj = NhanVien(cua_hang_id=sid, name=_clean(name), username=_clean(username), password=generate_password_hash(password),
                   userRole=UserRole.NHAN_VIEN, email=_clean(email), dienThoai=_clean(dienThoai),
                   maNhanVien=maNhanVien or generate_employee_code(sid), chucVu=chucVu, ngayVaoLam=ngayVaoLam, trangThai=True)
    try:
        _commit(obj)
        return True, 'Tao tai khoan nhan vien thanh cong!'
    except Exception as exc:
        return False, str(exc)


def load_accounts(q='', role='', page=1, page_size=5, cua_hang_id=None):
    query = _tenant_query(User, cua_hang_id).filter(User.type.in_(['admin', 'nhanVien']))
    if q:
        like = f'%{_clean(q)}%'
        query = query.filter(or_(User.name.ilike(like), User.username.ilike(like), User.email.ilike(like), User.dienThoai.ilike(like)))
    if role in ('admin', 'nhanVien'):
        query = query.filter(User.type == role)
    return query.order_by(User.id.desc()).paginate(page=page, per_page=page_size, error_out=False)


def count_accounts(q='', role='', cua_hang_id=None):
    query = _tenant_query(User, cua_hang_id).filter(User.type.in_(['admin', 'nhanVien']))
    if q:
        like = f'%{_clean(q)}%'
        query = query.filter(or_(User.name.ilike(like), User.username.ilike(like), User.email.ilike(like), User.dienThoai.ilike(like)))
    if role in ('admin', 'nhanVien'):
        query = query.filter(User.type == role)
    return query.count()


def get_account_by_id(user_id, cua_hang_id=None):
    return _tenant_query(User, cua_hang_id).filter(User.id == user_id, User.type.in_(['admin', 'nhanVien'])).first()


# ---------------------------------------------------------------------------
# Don hang / chi tiet don hang
# ---------------------------------------------------------------------------
def generate_order_code(cua_hang_id=None):
    return _next_code(DonHang, DonHang.maDonHang, 'DH', 10, cua_hang_id)


def get_order_by_id(ma_don_hang, cua_hang_id=None):
    q = _tenant_query(DonHang, cua_hang_id)
    return q.filter(or_(DonHang.id == ma_don_hang, DonHang.maDonHang == str(ma_don_hang))).first()


def get_unpaid_order(ma_don_hang, cua_hang_id=None):
    q = _tenant_query(DonHang, cua_hang_id).filter_by(trangThaiThanhToan='ChuaThanhToan')
    return q.filter(DonHang.maDonHang == str(ma_don_hang)).first()


def load_orders_by_customer(ma_khach_hang, cua_hang_id=None):
    q = _tenant_query(DonHang, cua_hang_id)
    customer = _tenant_query(KhachHang, cua_hang_id).filter(or_(KhachHang.id == ma_khach_hang, KhachHang.maKhachHang == str(ma_khach_hang))).first()
    if not customer:
        return []
    return q.filter_by(khach_hang_id=customer.id).order_by(DonHang.ngayDat.desc()).all()


def _orders_query(status='TatCa', q='', cua_hang_id=None):
    query = _tenant_query(DonHang, cua_hang_id)
    if status and status != 'TatCa':
        query = query.filter(DonHang.trangThai == status)
    if q:
        like = f'%{_clean(q)}%'
        query = query.join(KhachHang, DonHang.khach_hang_id == KhachHang.id).filter(or_(DonHang.maDonHang.ilike(like), KhachHang.dienThoai.ilike(like)))
    return query


def count_orders(status='TatCa', q='', cua_hang_id=None):
    return _orders_query(status, q, cua_hang_id).count()


def load_orders(status='TatCa', page=1, page_size=5, q='', cua_hang_id=None):
    return _orders_query(status, q, cua_hang_id).order_by(DonHang.ngayDat.desc()).paginate(page=page, per_page=page_size, error_out=False).items


def restore_order_stock(don_hang):
    sid = don_hang.cua_hang_id
    for detail in don_hang.chiTietDonHangs:
        product = _tenant_query(SanPham, sid).filter_by(id=detail.san_pham_id).first()
        if product:
            product.soLuong += detail.soLuong
    _commit()


def load_order_details(order_id, cua_hang_id=None):
    order = get_order_by_id(order_id, cua_hang_id)
    if not order:
        return []
    return ChiTietDonHang.query.filter_by(cua_hang_id=order.cua_hang_id, don_hang_id=order.id).all()


def count_pending_orders(cua_hang_id=None):
    return _tenant_query(DonHang, cua_hang_id).filter_by(trangThai='ChoXacNhan').count()


def get_allowed_order_statuses(trang_thai):
    rules = {'ChoXacNhan': ['ChoXacNhan', 'DaXacNhan', 'DaHuy'], 'DaXacNhan': ['DaXacNhan', 'DangGiao', 'DaHuy'],
             'DangGiao': ['DangGiao', 'DaGiao'], 'DaGiao': ['DaGiao'], 'DaHuy': ['DaHuy']}
    return rules.get(trang_thai, [])


def create_order(cua_hang_id=None, khach_hang_id=None, nhan_vien_id=None, chi_tiet=None, **data):
    sid = _sid(cua_hang_id)
    customer = _tenant_query(KhachHang, sid).filter_by(id=khach_hang_id).first()
    if not customer:
        raise ValueError('Khach hang khong thuoc cua hang nay.')
    if nhan_vien_id and not _tenant_query(NhanVien, sid).filter_by(id=nhan_vien_id).first():
        raise ValueError('Nhan vien khong thuoc cua hang nay.')
    order = DonHang(cua_hang_id=sid, maDonHang=data.get('maDonHang') or generate_order_code(sid), khach_hang_id=customer.id,
                     nhan_vien_id=nhan_vien_id, diaChiGiao=data.get('diaChiGiao'), ghiChu=data.get('ghiChu'),
                     phuongThucThanhToan=data.get('phuongThucThanhToan', 'COD'), trangThai=data.get('trangThai', 'ChoXacNhan'),
                     trangThaiThanhToan=data.get('trangThaiThanhToan', 'ChuaThanhToan'), tongTien=0)
    db.session.add(order)
    db.session.flush()
    total = Decimal('0')
    for item in chi_tiet or []:
        product = _tenant_query(SanPham, sid).filter_by(id=item.get('san_pham_id')).first()
        qty = int(item.get('soLuong', 0))
        if not product or qty <= 0 or product.soLuong < qty:
            db.session.rollback()
            raise ValueError('San pham khong hop le hoac khong du ton kho.')
        price = Decimal(str(item.get('donGia', product.giaBan)))
        amount = price * qty
        db.session.add(ChiTietDonHang(cua_hang_id=sid, don_hang_id=order.id, san_pham_id=product.id,
                                      soLuong=qty, donGia=price, thanhTien=amount))
        product.soLuong -= qty
        total += amount
    order.tongTien = total
    _commit()
    return order


# ---------------------------------------------------------------------------
# Quan ly kho
# ---------------------------------------------------------------------------
def generate_supplier_code(cua_hang_id=None):
    return _next_code(NhaCungCap, NhaCungCap.maNhaCungCap, 'NCC', 5, cua_hang_id)


def load_suppliers(keyword='', cua_hang_id=None, active_only=False):
    q = _tenant_query(NhaCungCap, cua_hang_id)
    if active_only:
        q = q.filter_by(trangThai=True)
    if keyword:
        like = f'%{_clean(keyword)}%'
        q = q.filter(or_(NhaCungCap.maNhaCungCap.ilike(like), NhaCungCap.tenNhaCungCap.ilike(like), NhaCungCap.dienThoai.ilike(like)))
    return q.order_by(NhaCungCap.id.desc()).all()


def get_supplier_by_id(supplier_id, cua_hang_id=None):
    q = _tenant_query(NhaCungCap, cua_hang_id)
    return q.filter(or_(NhaCungCap.id == supplier_id, NhaCungCap.maNhaCungCap == str(supplier_id))).first()


def create_supplier(cua_hang_id=None, **data):
    sid = _sid(cua_hang_id)
    obj = NhaCungCap(cua_hang_id=sid, maNhaCungCap=data.get('maNhaCungCap') or generate_supplier_code(sid),
                     tenNhaCungCap=_clean(data.get('tenNhaCungCap')), dienThoai=_clean(data.get('dienThoai')),
                     email=_clean(data.get('email')), diaChi=_clean(data.get('diaChi')), trangThai=data.get('trangThai', True))
    return _commit(obj)


def load_import_receipts(cua_hang_id=None, status=None):
    q = _tenant_query(NhapKho, cua_hang_id)
    if status:
        q = q.filter_by(trangThai=status)
    return q.order_by(NhapKho.ngayNhap.desc()).all()


def load_export_receipts(cua_hang_id=None, status=None):
    q = _tenant_query(XuatKho, cua_hang_id)
    if status:
        q = q.filter_by(trangThai=status)
    return q.order_by(XuatKho.ngayXuat.desc()).all()


def create_import_receipt(nha_cung_cap_id, nhan_vien_id, items, cua_hang_id=None, ghiChu=None, maPhieuNhap=None):
    sid = _sid(cua_hang_id)
    supplier = _tenant_query(NhaCungCap, sid).filter_by(id=nha_cung_cap_id).first()
    employee = _tenant_query(NhanVien, sid).filter_by(id=nhan_vien_id).first()
    if not supplier or not employee:
        raise ValueError('Nha cung cap/nhan vien khong thuoc cua hang.')
    receipt = NhapKho(cua_hang_id=sid, maPhieuNhap=maPhieuNhap or _next_code(NhapKho, NhapKho.maPhieuNhap, 'PN', 8, sid),
                      nha_cung_cap_id=supplier.id, nhan_vien_id=employee.id, ghiChu=ghiChu, trangThai='COMPLETED')
    db.session.add(receipt); db.session.flush()
    total = Decimal('0')
    for item in items:
        product = _tenant_query(SanPham, sid).filter_by(id=item.get('san_pham_id')).first()
        qty = int(item.get('soLuong', 0)); price = Decimal(str(item.get('giaNhap', 0)))
        if not product or qty <= 0 or price < 0:
            db.session.rollback(); raise ValueError('Chi tiet nhap kho khong hop le.')
        amount = qty * price
        db.session.add(ChiTietNhapKho(cua_hang_id=sid, nhap_kho_id=receipt.id, san_pham_id=product.id, soLuong=qty, giaNhap=price, thanhTien=amount))
        product.soLuong += qty; product.giaNhap = price; total += amount
    receipt.tongTien = total
    _commit(); return receipt


def create_export_receipt(nhan_vien_id, items, cua_hang_id=None, lyDo=None, ghiChu=None, maPhieuXuat=None):
    sid = _sid(cua_hang_id)
    employee = _tenant_query(NhanVien, sid).filter_by(id=nhan_vien_id).first()
    if not employee:
        raise ValueError('Nhan vien khong thuoc cua hang.')
    receipt = XuatKho(cua_hang_id=sid, maPhieuXuat=maPhieuXuat or _next_code(XuatKho, XuatKho.maPhieuXuat, 'PX', 8, sid),
                      nhan_vien_id=employee.id, lyDo=lyDo, ghiChu=ghiChu, trangThai='COMPLETED')
    db.session.add(receipt); db.session.flush()
    for item in items:
        product = _tenant_query(SanPham, sid).filter_by(id=item.get('san_pham_id')).first()
        qty = int(item.get('soLuong', 0))
        if not product or qty <= 0 or product.soLuong < qty:
            db.session.rollback(); raise ValueError('San pham khong hop le hoac khong du ton kho.')
        db.session.add(ChiTietXuatKho(cua_hang_id=sid, xuat_kho_id=receipt.id, san_pham_id=product.id, soLuong=qty))
        product.soLuong -= qty
    _commit(); return receipt


# ---------------------------------------------------------------------------
# Bao cao - thong ke
# ---------------------------------------------------------------------------
def get_report_date_range(period='7days', start_date=None, end_date=None):
    today = date.today()
    if period == 'today': return today, today
    if period == 'yesterday':
        d = today - timedelta(days=1); return d, d
    if period == '7days': return today - timedelta(days=6), today
    if period == '30days': return today - timedelta(days=29), today
    if period == 'this_month': return today.replace(day=1), today
    if period == 'last_month':
        last = today.replace(day=1) - timedelta(days=1); return last.replace(day=1), last
    if period == 'custom' and start_date and end_date:
        return start_date, end_date
    return today - timedelta(days=6), today


def get_dashboard_statistics(start_date=None, end_date=None, cua_hang_id=None):
    sid = _sid(cua_hang_id); today = date.today()
    start_date = start_date or today; end_date = end_date or today
    base = _tenant_query(DonHang, sid).filter(*_date_filter(DonHang.ngayDat, start_date, end_date))
    paid = base.filter(DonHang.trangThaiThanhToan == 'DaThanhToan')
    revenue = float(paid.with_entities(func.coalesce(func.sum(DonHang.tongTien), 0)).scalar() or 0)
    total_orders = base.count(); paid_orders = paid.count()
    units = db.session.query(func.coalesce(func.sum(ChiTietDonHang.soLuong), 0)).filter(
        ChiTietDonHang.cua_hang_id == sid, ChiTietDonHang.don_hang_id.in_(base.with_entities(DonHang.id)),
        ChiTietDonHang.don_hang_id.in_(paid.with_entities(DonHang.id))).scalar() or 0
    new_customers = _tenant_query(KhachHang, sid).filter(*_date_filter(KhachHang.ngayDangKy, start_date, end_date)).count()
    completed = base.filter(DonHang.trangThai == 'DaGiao').count(); cancelled = base.filter(DonHang.trangThai == 'DaHuy').count()
    return {'revenue': revenue, 'total_orders': total_orders, 'paid_orders': paid_orders,
            'average_order_value': revenue / paid_orders if paid_orders else 0, 'new_customers': new_customers,
            'units_sold': int(units), 'completed_orders': completed, 'cancelled_orders': cancelled,
            'cancellation_rate': round(cancelled / total_orders * 100, 1) if total_orders else 0}


def get_revenue_by_date(start_date, end_date, cua_hang_id=None):
    sid = _sid(cua_hang_id); result = []; current = start_date
    while current <= end_date:
        q = _tenant_query(DonHang, sid).filter(func.date(DonHang.ngayDat) == current)
        revenue = q.filter_by(trangThaiThanhToan='DaThanhToan').with_entities(func.coalesce(func.sum(DonHang.tongTien), 0)).scalar()
        result.append({'date': current.strftime('%d/%m'), 'revenue': float(revenue or 0), 'orders': q.count()})
        current += timedelta(days=1)
    return result


def get_order_status_statistics(start_date, end_date, cua_hang_id=None):
    sid = _sid(cua_hang_id); statuses = [('ChoXacNhan','Cho xac nhan'),('DaXacNhan','Da xac nhan'),('DangGiao','Dang giao'),('DaGiao','Da giao'),('DaHuy','Da huy')]
    return [{'code': code, 'name': name, 'count': _tenant_query(DonHang, sid).filter(*_date_filter(DonHang.ngayDat,start_date,end_date), DonHang.trangThai==code).count()} for code,name in statuses]


def get_top_products_report(start_date, end_date, limit=10, cua_hang_id=None):
    sid = _sid(cua_hang_id)
    rows = db.session.query(SanPham.maSanPham, SanPham.tenSanPham, SanPham.hinhAnh, DanhMuc.tenDanhMuc,
        SanPham.soLuong, SanPham.tonToiThieu, func.sum(ChiTietDonHang.soLuong).label('soLuongBan'),
        func.sum(ChiTietDonHang.thanhTien).label('doanhThu')).join(ChiTietDonHang, ChiTietDonHang.san_pham_id==SanPham.id).join(
        DonHang, DonHang.id==ChiTietDonHang.don_hang_id).join(DanhMuc, DanhMuc.id==SanPham.danhMuc_id).filter(
        SanPham.cua_hang_id==sid, ChiTietDonHang.cua_hang_id==sid, DonHang.cua_hang_id==sid,
        *_date_filter(DonHang.ngayDat,start_date,end_date), DonHang.trangThaiThanhToan=='DaThanhToan').group_by(
        SanPham.id, SanPham.maSanPham, SanPham.tenSanPham, SanPham.hinhAnh, DanhMuc.tenDanhMuc, SanPham.soLuong, SanPham.tonToiThieu).order_by(
        func.sum(ChiTietDonHang.soLuong).desc()).limit(limit).all()
    return [{'maSanPham':r.maSanPham,'tenSanPham':r.tenSanPham,'hinhAnh':r.hinhAnh,'tenDanhMuc':r.tenDanhMuc,
             'soLuong':r.soLuong,'tonToiThieu':r.tonToiThieu,'soLuongBan':int(r.soLuongBan or 0),'doanhThu':float(r.doanhThu or 0)} for r in rows]

def get_low_stock_products(limit=10, cua_hang_id=None):
    return _tenant_query(SanPham,cua_hang_id).filter(SanPham.trangThai.is_(True), SanPham.soLuong<=SanPham.tonToiThieu).order_by(SanPham.soLuong.asc()).limit(limit).all()

def get_category_report(start_date, end_date, cua_hang_id=None):
    sid = _sid(cua_hang_id)
    rows = db.session.query(DanhMuc.tenDanhMuc, func.sum(ChiTietDonHang.soLuong).label('soLuong'), func.sum(ChiTietDonHang.thanhTien).label('doanhThu')).join(
        SanPham,DanhMuc.id==SanPham.danhMuc_id).join(ChiTietDonHang,SanPham.id==ChiTietDonHang.san_pham_id).join(
        DonHang,DonHang.id==ChiTietDonHang.don_hang_id).filter(DanhMuc.cua_hang_id==sid,SanPham.cua_hang_id==sid,
        ChiTietDonHang.cua_hang_id==sid,DonHang.cua_hang_id==sid,*_date_filter(DonHang.ngayDat,start_date,end_date),
        DonHang.trangThaiThanhToan=='DaThanhToan').group_by(DanhMuc.id,DanhMuc.tenDanhMuc).all()
    total = sum(float(r.doanhThu or 0) for r in rows)
    return [{'name':r.tenDanhMuc,'quantity':int(r.soLuong or 0),'revenue':float(r.doanhThu or 0),
             'percentage':round(float(r.doanhThu or 0)/total*100,1) if total else 0} for r in rows]


def get_customer_report(start_date, end_date, cua_hang_id=None):
    sid = _sid(cua_hang_id)
    rows = db.session.query(DonHang.khach_hang_id, func.count(DonHang.id).label('soDon'), func.sum(DonHang.tongTien).label('tongTien')).filter(
        DonHang.cua_hang_id==sid,*_date_filter(DonHang.ngayDat,start_date,end_date),DonHang.trangThaiThanhToan=='DaThanhToan').group_by(DonHang.khach_hang_id).all()
    return {'total_customers':len(rows),'returning_customers':sum(r.soDon>=2 for r in rows),
            'one_time_customers':sum(r.soDon==1 for r in rows),'total_revenue':sum(float(r.tongTien or 0) for r in rows)}


def get_top_customers(start_date, end_date, limit=10, cua_hang_id=None):
    sid = _sid(cua_hang_id)
    return db.session.query(KhachHang.maKhachHang,KhachHang.name,KhachHang.dienThoai,
        func.count(DonHang.id).label('soDon'),func.sum(DonHang.tongTien).label('tongTien')).join(
        DonHang,DonHang.khach_hang_id==KhachHang.id).filter(KhachHang.cua_hang_id==sid,DonHang.cua_hang_id==sid,
        *_date_filter(DonHang.ngayDat,start_date,end_date),DonHang.trangThaiThanhToan=='DaThanhToan').group_by(
        KhachHang.id,KhachHang.maKhachHang,KhachHang.name,KhachHang.dienThoai).order_by(func.sum(DonHang.tongTien).desc()).limit(limit).all()


def get_behavior_report(start_date, end_date, cua_hang_id=None):
    sid = _sid(cua_hang_id)
    rows = db.session.query(HanhVi.loaiHanhVi,func.count(HanhVi.id).label('soLuong')).filter(
        HanhVi.cua_hang_id==sid,*_date_filter(HanhVi.thoiGian,start_date,end_date)).group_by(HanhVi.loaiHanhVi).order_by(func.count(HanhVi.id).desc()).all()
    return [{'type':r.loaiHanhVi,'count':int(r.soLuong)} for r in rows]


def get_most_viewed_products(start_date, end_date, limit=10, cua_hang_id=None):
    sid = _sid(cua_hang_id)
    return db.session.query(SanPham.tenSanPham,func.count(HanhVi.id).label('luotXem')).join(
        HanhVi,HanhVi.maSanPham_id==SanPham.id).filter(SanPham.cua_hang_id==sid,HanhVi.cua_hang_id==sid,
        HanhVi.loaiHanhVi=='XEM',*_date_filter(HanhVi.thoiGian,start_date,end_date)).group_by(SanPham.id,SanPham.tenSanPham).order_by(func.count(HanhVi.id).desc()).limit(limit).all()


def get_payment_statistics(start_date, end_date, cua_hang_id=None):
    sid = _sid(cua_hang_id)
    rows = db.session.query(DonHang.phuongThucThanhToan,func.count(DonHang.id).label('soDon'),func.sum(DonHang.tongTien).label('doanhThu')).filter(
        DonHang.cua_hang_id==sid,*_date_filter(DonHang.ngayDat,start_date,end_date)).group_by(DonHang.phuongThucThanhToan).order_by(func.count(DonHang.id).desc()).all()
    return [{'method':r.phuongThucThanhToan,'orders':int(r.soDon),'revenue':float(r.doanhThu or 0)} for r in rows]


def get_cancelled_orders(start_date, end_date, limit=10, cua_hang_id=None):
    return _tenant_query(DonHang,cua_hang_id).filter(*_date_filter(DonHang.ngayDat,start_date,end_date),DonHang.trangThai=='DaHuy').order_by(DonHang.ngayDat.desc()).limit(limit).all()


def get_recent_orders(limit=10, cua_hang_id=None):
    return _tenant_query(DonHang,cua_hang_id).order_by(DonHang.ngayDat.desc()).limit(limit).all()


def get_association_rule_report(limit=10, cua_hang_id=None):
    sid = _sid(cua_hang_id)
    from nycosmetics.data_mining.market_basket import get_apriori_rules
    rules = get_apriori_rules(cua_hang_id=sid)
    if rules is None or rules.empty:
        return []
    products = _tenant_query(SanPham,sid).all()
    product_map = {p.maSanPham:p.tenSanPham for p in products}
    result=[]
    for _, rule in rules.head(limit).iterrows():
        a=list(rule['antecedents']); c=list(rule['consequents'])
        result.append({'antecedent':', '.join(product_map.get(x,f'Khong tim thay ({x})') for x in a),
                       'consequent':', '.join(product_map.get(x,f'Khong tim thay ({x})') for x in c),
                       'support':round(float(rule['support'])*100,2),'confidence':round(float(rule['confidence'])*100,2),'lift':round(float(rule['lift']),2)})
    return result


# ---------------------------------------------------------------------------
# Hanh vi
# ---------------------------------------------------------------------------
def generate_behavior_code(cua_hang_id=None):
    return _next_code(HanhVi,HanhVi.maHanhVi,'HV',8,cua_hang_id)


def add_behavior(user_id, ma_san_pham, loai_hanh_vi, cua_hang_id=None, du_lieu_bo_sung=None):
    sid=_sid(cua_hang_id)
    product=get_product_by_id(ma_san_pham,sid)
    if not product or not loai_hanh_vi:
        return None
    user = _tenant_query(User,sid).filter_by(id=user_id).first() if user_id else None
    if user_id and not user:
        return None
    obj=HanhVi(cua_hang_id=sid,maHanhVi=generate_behavior_code(sid),userId=user.id if user else None,
               maSanPham_id=product.id,loaiHanhVi=_clean(loai_hanh_vi),thoiGian=datetime.utcnow(),du_lieu_bo_sung=du_lieu_bo_sung)
    return _commit(obj)

def get_user_behaviors(user_id, cua_hang_id=None):
    return HanhVi.query.filter_by(cua_hang_id=_sid(cua_hang_id),userId=user_id).order_by(HanhVi.thoiGian.desc()).all()

def get_product_behaviors(ma_san_pham, cua_hang_id=None):
    product=get_product_by_id(ma_san_pham,cua_hang_id)
    if not product: return []
    return HanhVi.query.filter_by(cua_hang_id=product.cua_hang_id,maSanPham_id=product.id).order_by(HanhVi.thoiGian.desc()).all()

def get_all_behaviors(cua_hang_id=None):
    return HanhVi.query.filter_by(cua_hang_id=_sid(cua_hang_id)).order_by(HanhVi.thoiGian.desc()).all()

def get_behaviors_by_type(loai_hanh_vi, cua_hang_id=None):
    return HanhVi.query.filter_by(cua_hang_id=_sid(cua_hang_id),loaiHanhVi=loai_hanh_vi).order_by(HanhVi.thoiGian.desc()).all()


# Common CRUD helpers for update/deactivate, all tenant-scoped
def update_product(product_id, cua_hang_id=None, **fields):
    obj=get_product_by_id(product_id,cua_hang_id)
    if not obj: return None
    allowed={'tenSanPham','danhMuc_id','thuongHieu_id','giaBan','giaNhap','soLuong','tonToiThieu','hinhAnh','moTa','thanhPhan','congDung','trangThai'}
    for key,value in fields.items():
        if key in allowed: setattr(obj,key,value)
    _commit(); return obj


def update_category(category_id, cua_hang_id=None, **fields):
    obj=get_category_by_id(category_id,cua_hang_id)
    if not obj: return None
    for key in ('tenDanhMuc','moTa','trangThai'):
        if key in fields: setattr(obj,key,fields[key])
    _commit(); return obj


def update_brand(brand_id, cua_hang_id=None, **fields):
    obj=get_brand_by_id(brand_id,cua_hang_id)
    if not obj: return None
    for key in ('tenThuongHieu','quocGia','logo','moTa','trangThai'):
        if key in fields: setattr(obj,key,fields[key])
    _commit(); return obj


def delete_or_deactivate(model, record_id, cua_hang_id=None, soft=True):
    obj=_tenant_query(model,cua_hang_id).filter_by(id=record_id).first()
    if not obj: return False
    if soft and hasattr(obj,'trangThai'):
        obj.trangThai=False
    else:
        db.session.delete(obj)
    _commit(); return True

def get_active_subscription(cua_hang_id):

    now = datetime.utcnow()

    return DangKyDichVu.query.filter(
        DangKyDichVu.cua_hang_id == cua_hang_id,
        DangKyDichVu.trang_thai == 'ACTIVE',
        DangKyDichVu.ngay_bat_dau <= now,
        DangKyDichVu.ngay_ket_thuc > now
    ).order_by(
        DangKyDichVu.ngay_bat_dau.desc()
    ).first()

def kiem_tra_gioi_han_nhan_vien(cua_hang_id):

    # 1. Lấy gói dịch vụ đang sử dụng
    dang_ky = get_active_subscription(cua_hang_id)

    if not dang_ky:
        return False, "Cửa hàng chưa có gói dịch vụ đang hoạt động!"

    # 2. Lấy giới hạn nhân viên của gói
    gioi_han = dang_ky.goi_dich_vu.gioi_han_nhan_vien

    # NULL = Không giới hạn
    if gioi_han is None:
        return True, None

    # 3. Đếm tổng Admin cửa hàng + Nhân viên
    tong_nhan_su = User.query.filter(
        User.cua_hang_id == cua_hang_id,
        User.userRole.in_([
            UserRole.ADMIN,
            UserRole.NHAN_VIEN
        ])
    ).count()

    # 4. Kiểm tra giới hạn
    if tong_nhan_su >= gioi_han:
        return False, (
            f"Gói dịch vụ hiện tại chỉ cho phép tối đa "
            f"{gioi_han} tài khoản nhân sự "
            f"(bao gồm Admin cửa hàng và nhân viên). "
            f"Cửa hàng hiện đã có {tong_nhan_su} tài khoản."
        )

    return True, None


def kiem_tra_gioi_han_san_pham(cua_hang_id):

    # 1. Lấy gói dịch vụ đang hoạt động
    dang_ky = get_active_subscription(cua_hang_id)

    if not dang_ky:
        return False, "Cửa hàng chưa có gói dịch vụ đang hoạt động!"

    # 2. Lấy giới hạn sản phẩm
    gioi_han = dang_ky.goi_dich_vu.gioi_han_san_pham

    # NULL = Không giới hạn
    if gioi_han is None:
        return True, None

    # 3. Đếm tổng sản phẩm của cửa hàng
    tong_san_pham = SanPham.query.filter_by(
        cua_hang_id=cua_hang_id
    ).count()

    # 4. Kiểm tra giới hạn
    if tong_san_pham >= gioi_han:
        return False, (
            f"Gói dịch vụ hiện tại chỉ cho phép tối đa "
            f"{gioi_han} sản phẩm. "
            f"Cửa hàng hiện đã có {tong_san_pham} sản phẩm. "
            f"Vui lòng nâng cấp gói dịch vụ để thêm sản phẩm!"
        )

    return True, None
