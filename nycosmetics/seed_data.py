import json
import os
from datetime import datetime, date, timedelta
from pathlib import Path

from werkzeug.datastructures import FileStorage
from werkzeug.security import generate_password_hash

from nycosmetics import app, db, dao
from nycosmetics.models import (
    UserRole,
    AdminNYSaaS,
    TaiKhoanSaaS,
    CuaHang,
    CauHinhGiaoDien,
    GoiDichVu,
    Admin,
    NhanVien,
    KhachHang,
    DanhMuc,
    ThuongHieu,
    SanPham, ThanhToan, DangKyDichVu,
)

# ============================================================
# CẤU HÌNH ĐƯỜNG DẪN DỮ LIỆU
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"


def load_json(file_name):
    file_path = DATA_DIR / file_name
    with file_path.open("r", encoding="utf-8") as file:
        return json.load(file)


# ============================================================
# THÔNG TIN TÀI KHOẢN QUẢN TRỊ VIÊN NYSaaS
# ============================================================

PLATFORM_ADMIN_USERNAME = "adminnysaas"
PLATFORM_ADMIN_PASSWORD = "Admin@123456"

# ============================================================
# THÔNG TIN TÀI KHOẢN SaaS VÀ CỬA HÀNG MẪU
# ============================================================

SAAS_USERNAME = "khachnysaas"
SAAS_PASSWORD = "SaaS@123456"

STORE_NAME = "NYCosmetics"
STORE_SLUG = "nycosmetics"


# ============================================================
# TẠO QUẢN TRỊ VIÊN NỀN TẢNG NYSaaS
# ============================================================

def create_platform_admin():
    admin = AdminNYSaaS.query.filter_by(
        username=PLATFORM_ADMIN_USERNAME
    ).first()

    if admin:
        print("Tài khoản quản trị viên NYSaaS đã tồn tại!")
        return admin

    admin = AdminNYSaaS(
        username=PLATFORM_ADMIN_USERNAME,
        password=generate_password_hash(PLATFORM_ADMIN_PASSWORD),
        ho_ten="Quản trị viên nền tảng NYSaaS",
        email="adminnysaas@gmail.com",
        trang_thai="ACTIVE"
    )

    db.session.add(admin)
    db.session.flush()

    print("Đã tạo tài khoản quản trị viên NYSaaS")
    return admin

# ============================================================
# TẠO TÀI KHOẢN SaaS
# ============================================================

def create_saas_account():
    account = TaiKhoanSaaS.query.filter_by(
        username=SAAS_USERNAME
    ).first()

    if account:
        print("Tài khoản SaaS đã tồn tại!")
        return account

    account = TaiKhoanSaaS(
        username=SAAS_USERNAME,
        password=generate_password_hash(SAAS_PASSWORD),
        ho_ten="Khách hàng NYSaaS",
        email="khachnysaas@gmail.com",
        so_dien_thoai="0909000001",
        trang_thai="ACTIVE"
    )

    db.session.add(account)
    db.session.flush()

    print("Đã tạo tài khoản SaaS")
    return account


# ============================================================
# TẠO CỬA HÀNG
# ============================================================

def create_store(account):
    store = CuaHang.query.filter_by(
        slug=STORE_SLUG
    ).first()

    if store:
        if store.tai_khoan_saas_id != account.id:
            raise Exception(
                "Slug cửa hàng đã thuộc tài khoản SaaS khác!"
            )

        print("Cửa hàng NYCosmetics đã tồn tại!")
    else:
        store = CuaHang(
            tai_khoan_saas_id=account.id,
            ten_cua_hang=STORE_NAME,
            slug=STORE_SLUG,
            email="contactnycosmetics@gmail.com",
            so_dien_thoai="0909000002",
            dia_chi="Thành phố Hồ Chí Minh",
            trang_thai="ACTIVE"
        )

        db.session.add(store)
        db.session.flush()

        print("Đã tạo cửa hàng NYCosmetics")

    # Tạo cấu hình giao diện cho cửa hàng
    theme = CauHinhGiaoDien.query.filter_by(
        cua_hang_id=store.id
    ).first()

    if not theme:
        BASE_DIR = os.path.dirname(os.path.abspath(__file__))

        IMAGE_DIR = os.path.join(
            BASE_DIR,
            "static",
            "pictures",
            "stores"
        )

        # Upload logo
        with open(os.path.join(IMAGE_DIR, "logo.png"), "rb") as f:
            logo_path = dao.upload_image(
                file=FileStorage(stream=f, filename="logo.png"),
                ma_file="logo",
                cua_hang_id=store.id
            )

        # Upload banner
        with open(os.path.join(IMAGE_DIR, "banner.png"), "rb") as f:
            banner_path = dao.upload_image(
                file=FileStorage(stream=f, filename="banner.png"),
                ma_file="banner",
                cua_hang_id=store.id
            )

        # Upload favicon
        with open(os.path.join(IMAGE_DIR, "favicon.png"), "rb") as f:
            favicon_path = dao.upload_image(
                file=FileStorage(stream=f, filename="favicon.png"),
                ma_file="favicon",
                cua_hang_id=store.id
            )

        theme = CauHinhGiaoDien(
            cua_hang_id=store.id,
            ten_thuong_hieu="NYCosmetics",
            mau_chu_dao="#D98FA5",
            mau_phu="#FFFFFF",
            font_chu="Roboto",
            mo_ta="Cửa hàng mỹ phẩm NYCosmetics",
            logo = logo_path,
            banner = banner_path,
            favicon = favicon_path
        )

        db.session.add(theme)
        print("Đã tạo cấu hình giao diện cửa hàng")

    db.session.flush()
    return store

# Tạo gói dịch vụ
def create_service_packages():
    packages = [
        {
            "ten_goi": "Gói Cơ Bản (Starter)",
            "mo_ta": "Phù hợp cho cửa hàng mỹ phẩm nhỏ mới bắt đầu kinh doanh.",
            "gia": 299000,
            "thoi_han_ngay": 30,
            "gioi_han_nhan_vien": 3,
            "gioi_han_san_pham": 200,
        },
        {
            "ten_goi": "Gói Chuyên Nghiệp (Pro)",
            "mo_ta": "Đầy đủ tính năng quản lý kho, đơn hàng và phân tích hành vi khách hàng.",
            "gia": 599000,
            "thoi_han_ngay": 30,
            "gioi_han_nhan_vien": 10,
            "gioi_han_san_pham": 1000,
        },
        {
            "ten_goi": "Gói Doanh Nghiệp (Enterprise)",
            "mo_ta": "Không giới hạn quy mô sản phẩm và nhân sự, tối ưu vận hành.",
            "gia": 1199000,
            "thoi_han_ngay": 30,
            "gioi_han_nhan_vien": 50,
            "gioi_han_san_pham": 10000,
        },
    ]

    for pkg in packages:
        existing = GoiDichVu.query.filter_by(ten_goi=pkg["ten_goi"]).first()
        if not existing:
            db.session.add(GoiDichVu(**pkg, trang_thai="ACTIVE"))

    db.session.flush()
    print("Đã khởi tạo dữ liệu mẫu cho bảng goi_dich_vu")


# ============================================================
# TẠO ĐĂNG KÝ GÓI DỊCH VỤ MẪU CHO CỬA HÀNG
# ============================================================

def create_sample_subscription(account, store):

    # Chọn gói Pro làm gói đăng ký mẫu
    package = GoiDichVu.query.filter_by(
        ten_goi="Gói Chuyên Nghiệp (Pro)",
        trang_thai="ACTIVE"
    ).first()

    if not package:
        raise Exception("Không tìm thấy gói dịch vụ Pro!")

    # Mã giao dịch cố định để tránh tạo dữ liệu trùng khi chạy lại
    transaction_code = "DEMO-NYCOSMETICS-PRO-001"

    # Kiểm tra thanh toán mẫu đã tồn tại chưa
    existing_payment = ThanhToan.query.filter_by(
        ma_giao_dich=transaction_code
    ).first()

    if existing_payment:
        print("Đăng ký gói dịch vụ mẫu đã tồn tại!")
        return existing_payment.dang_ky_dich_vu

    now = datetime.utcnow()

    # Tìm đăng ký ACTIVE đã có của cửa hàng với gói Pro
    subscription = DangKyDichVu.query.filter_by(
        tai_khoan_saas_id=account.id,
        cua_hang_id=store.id,
        goi_dich_vu_id=package.id,
        trang_thai="ACTIVE"
    ).first()

    # Nếu chưa có thì tạo đăng ký mới
    if not subscription:

        subscription = DangKyDichVu(
            tai_khoan_saas_id=account.id,
            cua_hang_id=store.id,
            goi_dich_vu_id=package.id,

            # Lưu thông tin gói tại thời điểm đăng ký
            gia_tai_thoi_diem_dang_ky=package.gia,
            thoi_han_ngay_tai_thoi_diem_dang_ky=package.thoi_han_ngay,

            ngay_bat_dau=now,
            ngay_ket_thuc=now + timedelta(
                days=package.thoi_han_ngay
            ),

            trang_thai="ACTIVE",
            ly_do_ket_thuc=None
        )

        db.session.add(subscription)
        db.session.flush()

        print("Đã tạo đăng ký gói Pro cho cửa hàng NYCosmetics")

    # Tạo thanh toán mẫu tương ứng
    payment = ThanhToan(
        dang_ky_id=subscription.id,
        ma_giao_dich=transaction_code,
        ma_giao_dich_cong_thanh_toan=None,
        so_tien=subscription.gia_tai_thoi_diem_dang_ky,
        don_vi_tien_te="VND",
        phuong_thuc="BANK_TRANSFER",
        trang_thai="SUCCESS",
        ngay_thanh_toan=now,
        du_lieu_cong_thanh_toan=None
    )

    db.session.add(payment)
    db.session.flush()

    print("Đã tạo thanh toán mẫu thành công!")

    return subscription

# ============================================================
# TẠO ADMIN CỬA HÀNG
# ============================================================

def create_admin(store_id):
    admin = Admin.query.filter_by(
        cua_hang_id=store_id,
        username="admin"
    ).first()

    if admin:
        print("Tài khoản admin đã tồn tại!")
        return admin

    admin = Admin(
        cua_hang_id=store_id,
        name="Quản trị viên NYCosmetics",
        username="admin",
        password=generate_password_hash("Admin@123"),
        userRole=UserRole.ADMIN,
        avatar=None,
        email="admin@nycosmetics.test",
        dienThoai="0909000011",
        maAdmin="AD000001"
    )

    db.session.add(admin)
    db.session.flush()

    print("Đã tạo tài khoản ADMIN")
    return admin


# ============================================================
# TẠO NHÂN VIÊN
# ============================================================

def create_nhan_vien(store_id):
    nhan_vien = NhanVien.query.filter_by(
        cua_hang_id=store_id,
        username="nhanvien01"
    ).first()

    if nhan_vien:
        print("Tài khoản nhân viên đã tồn tại!")
        return nhan_vien

    nhan_vien = NhanVien(
        cua_hang_id=store_id,
        name="Nhân viên NYCosmetics 01",
        username="nhanvien01",
        password=generate_password_hash("NhanVien@123"),
        userRole=UserRole.NHAN_VIEN,
        avatar=None,
        email="nhanvien01@nycosmetics.test",
        dienThoai="0909000012",
        maNhanVien="NV000001",
        chucVu="Nhân viên bán hàng",
        ngayVaoLam=date.today(),
        trangThai=True
    )

    db.session.add(nhan_vien)
    db.session.flush()

    print("Đã tạo tài khoản NHÂN VIÊN")
    return nhan_vien


# ============================================================
# TẠO KHÁCH HÀNG
# ============================================================

def create_khach_hang(store_id):
    khach_hang = KhachHang.query.filter_by(
        cua_hang_id=store_id,
        username="khachhang01"
    ).first()

    if khach_hang:
        print("Tài khoản khách hàng đã tồn tại!")
        return khach_hang

    khach_hang = KhachHang(
        cua_hang_id=store_id,
        name="Khách hàng mẫu",
        username="khachhang01",
        password=generate_password_hash("KhachHang@123"),
        userRole=UserRole.KHACH_HANG,
        avatar=None,
        email="khachhang01@nycosmetics.test",
        dienThoai="0909000013",
        maKhachHang="KH000001",
        gioiTinh="Nữ",
        ngaySinh=date(2000, 1, 1),
        diaChi="Thành phố Hồ Chí Minh",
        ngayDangKy=datetime.utcnow(),
        trangThai=True
    )

    db.session.add(khach_hang)
    db.session.flush()

    print("Đã tạo tài khoản KHÁCH HÀNG")
    return khach_hang


# ============================================================
# IMPORT DANH MỤC
# ============================================================

def import_categories(store_id):
    categories = load_json("category.json")
    count = 0

    for item in categories:

        existing = DanhMuc.query.filter_by(
            cua_hang_id=store_id,
            maDanhMuc=item["maDanhMuc"]
        ).first()

        if existing:
            print(f"Danh mục {item['maDanhMuc']} đã tồn tại.")
            continue

        category = DanhMuc(
            cua_hang_id=store_id,
            maDanhMuc=item["maDanhMuc"],
            tenDanhMuc=item["tenDanhMuc"],
            moTa=item.get("moTa"),
            trangThai=item.get("trangThai", True)
        )

        db.session.add(category)
        count += 1

    db.session.flush()
    print(f"Đã thêm {count} danh mục.")


# ============================================================
# IMPORT THƯƠNG HIỆU
# ============================================================

def import_brands(store_id):
    brands = load_json("brand.json")
    count = 0

    for item in brands:

        existing = ThuongHieu.query.filter_by(
            cua_hang_id=store_id,
            maThuongHieu=item["maThuongHieu"]
        ).first()

        if existing:
            print(f"Thương hiệu {item['maThuongHieu']} đã tồn tại.")
            continue

        brand = ThuongHieu(
            cua_hang_id=store_id,
            maThuongHieu=item["maThuongHieu"],
            tenThuongHieu=item["tenThuongHieu"],
            quocGia=item.get("quocGia"),
            logo=item.get("logo"),
            moTa=item.get("moTa"),
            trangThai=item.get("trangThai", True)
        )

        db.session.add(brand)
        count += 1

    db.session.flush()
    print(f"Đã thêm {count} thương hiệu.")


# ============================================================
# IMPORT SẢN PHẨM
# ============================================================

def import_products(store_id):
    # Lấy danh mục và thương hiệu theo cửa hàng hiện tại
    categories = {
        item.maDanhMuc: item
        for item in DanhMuc.query.filter_by(
            cua_hang_id=store_id
        ).all()
    }

    brands = {
        item.maThuongHieu: item
        for item in ThuongHieu.query.filter_by(
            cua_hang_id=store_id
        ).all()
    }

    products = load_json("product.json")
    count = 0
    skipped = 0

    for item in products:

        existing = SanPham.query.filter_by(
            cua_hang_id=store_id,
            maSanPham=item["maSanPham"]
        ).first()

        if existing:
            print(f"Sản phẩm {item['maSanPham']} đã tồn tại.")
            continue

        category = categories.get(item["maDanhMuc"])
        if not category:
            print(
                f"Không tìm thấy danh mục {item['maDanhMuc']} "
                f"của sản phẩm {item['maSanPham']}."
            )
            skipped += 1
            continue

        brand = brands.get(item["maThuongHieu"])
        if not brand:
            print(
                f"Không tìm thấy thương hiệu {item['maThuongHieu']} "
                f"của sản phẩm {item['maSanPham']}."
            )
            skipped += 1
            continue

        product = SanPham(
            cua_hang_id=store_id,
            maSanPham=item["maSanPham"],
            tenSanPham=item["tenSanPham"],
            danhMuc_id=category.id,
            thuongHieu_id=brand.id,
            giaBan=item["giaBan"],
            giaNhap=item.get("giaNhap", 0),
            soLuong=item.get("soLuong", 0),
            tonToiThieu=item.get("tonToiThieu", 0),
            hinhAnh=item.get("hinhAnh"),
            moTa=item.get("moTa"),
            thanhPhan=item.get("thanhPhan"),
            congDung=item.get("congDung"),
            trangThai=item.get("trangThai", True)
        )

        db.session.add(product)
        count += 1

    db.session.flush()

    print(f"Đã thêm {count} sản phẩm.")
    print(f"Bỏ qua {skipped} sản phẩm do thiếu danh mục/thương hiệu.")


# ============================================================
# KIỂM TRA CÁC BẢNG TRONG MYSQL
# ============================================================

def check_database_tables():
    print("\nSỐ BẢNG ĐƯỢC KHAI BÁO TRONG MODEL:")
    print(len(db.metadata.tables))

    inspector = db.inspect(db.engine)
    table_names = inspector.get_table_names()

    print("\nDANH SÁCH BẢNG THỰC TẾ TRONG MYSQL:")
    for table_name in table_names:
        print("-", table_name)

    print("\nTỔNG SỐ BẢNG THỰC TẾ:", len(table_names))


# ============================================================
# CHẠY IMPORT
# ============================================================

if __name__ == "__main__":

    with app.app_context():

        print("BẮT ĐẦU TẠO BẢNG VÀ IMPORT DỮ LIỆU MẪU")

        try:
            db.create_all()
            check_database_tables()

            # Tạo tài khoản quản trị viên nền tảng NYSaaS
            create_platform_admin()

            create_service_packages()

            # Tạo tài khoản SaaS và cửa hàng
            account = create_saas_account()
            store = create_store(account)

            # Tạo đăng ký gói dịch vụ mẫu cho cửa hàng
            create_sample_subscription(account, store)

            # Tạo tài khoản người dùng thuộc cửa hàng
            create_admin(store.id)
            create_nhan_vien(store.id)
            create_khach_hang(store.id)

            # Import dữ liệu cửa hàng
            import_categories(store.id)
            import_brands(store.id)
            import_products(store.id)

            db.session.commit()

            print("\nIMPORT DỮ LIỆU HOÀN TẤT!")

            print("\nTÀI KHOẢN ĐĂNG NHẬP MẪU:")
            print("Platform Admin : adminnysaas / Admin@123456")
            print("SaaS       : khachnysaas / SaaS@123456")
            print("Admin      : admin / Admin@123")
            print("Nhân viên  : nhanvien01 / NhanVien@123")
            print("Khách hàng : khachhang01 / KhachHang@123")

        except Exception as error:
            db.session.rollback()
            print("\nCÓ LỖI KHI TẠO BẢNG HOẶC IMPORT DỮ LIỆU:")
            print(error)
            raise
