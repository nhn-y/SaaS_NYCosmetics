
from datetime import datetime

from flask_login import UserMixin
from sqlalchemy import UniqueConstraint, Index, CheckConstraint

from nycosmetics import db


# ============================================================
# 0. PHÂN QUYỀN TÀI KHOẢN CỬA HÀNG
# ============================================================

class UserRole:
    KHACH_HANG = 0
    ADMIN = 1
    NHAN_VIEN = 2


# ============================================================
# PHÂN HỆ 1: QUẢN LÝ NỀN TẢNG NYSaaS
# ============================================================

# ============================================================
# 1. ADMIN NYSaaS
# Quản trị viên nền tảng, độc lập với Admin cửa hàng
# ============================================================

class AdminNYSaaS(UserMixin, db.Model):
    __tablename__ = "admin_nysaas"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    username = db.Column(db.String(100), nullable=False, unique=True)
    password = db.Column(db.String(255), nullable=False)
    ho_ten = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(150), nullable=False, unique=True)

    trang_thai = db.Column(
        db.Enum("ACTIVE", "LOCKED", name="admin_nysaas_status"),
        nullable=False,
        default="ACTIVE"
    )

    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )

    def __str__(self):
        return self.ho_ten


# ============================================================
# 2. TÀI KHOẢN SaaS
# Một tài khoản có thể quản lý nhiều cửa hàng
# ============================================================

class TaiKhoanSaaS(UserMixin, db.Model):
    __tablename__ = "tai_khoan_saas"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    username = db.Column(db.String(100), nullable=False, unique=True)
    password = db.Column(db.String(255), nullable=False)

    ho_ten = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(150), nullable=False, unique=True)
    so_dien_thoai = db.Column(db.String(20))

    trang_thai = db.Column(
        db.Enum(
            "ACTIVE", "LOCKED",
            name="tai_khoan_saas_status"
        ),
        nullable=False,
        default="ACTIVE"
    )

    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )

    cua_hangs = db.relationship(
        "CuaHang",
        back_populates="tai_khoan_saas",
        lazy=True
    )

    dang_ky_dich_vus = db.relationship(
        "DangKyDichVu",
        back_populates="tai_khoan_saas",
        lazy=True
    )

    def __str__(self):
        return self.ho_ten


# ============================================================
# 3. CỬA HÀNG
# ============================================================

class CuaHang(db.Model):
    __tablename__ = "cua_hang"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    tai_khoan_saas_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tai_khoan_saas.id"),
        nullable=False
    )

    ten_cua_hang = db.Column(db.String(150), nullable=False)
    slug = db.Column(db.String(100), nullable=False, unique=True)

    email = db.Column(db.String(150), nullable=False)
    so_dien_thoai = db.Column(db.String(10), nullable=False)
    dia_chi = db.Column(db.String(255))

    trang_thai = db.Column(
        db.Enum(
            "ACTIVE", "READ_ONLY", "CLOSED",
            name="cua_hang_status"
        ),
        nullable=False,
        default="ACTIVE"
    )

    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )

    tai_khoan_saas = db.relationship(
        "TaiKhoanSaaS",
        back_populates="cua_hangs"
    )

    dang_ky_dich_vus = db.relationship(
        "DangKyDichVu",
        back_populates="cua_hang",
        lazy=True
    )

    cau_hinh_giao_dien = db.relationship(
        "CauHinhGiaoDien",
        back_populates="cua_hang",
        uselist=False,
        cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("idx_cua_hang_tai_khoan", "tai_khoan_saas_id"),
        Index("idx_cua_hang_trang_thai", "trang_thai"),
    )

    def __str__(self):
        return self.ten_cua_hang


# ============================================================
# 4. CẤU HÌNH GIAO DIỆN
# ============================================================

class CauHinhGiaoDien(db.Model):
    __tablename__ = "cau_hinh_giao_dien"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    cua_hang_id = db.Column(
        db.BigInteger,
        db.ForeignKey("cua_hang.id"),
        nullable=False,
        unique=True
    )

    ten_thuong_hieu = db.Column(db.String(150))
    logo = db.Column(db.String(500))
    favicon = db.Column(db.String(500))

    mau_chu_dao = db.Column(
        db.String(20),
        nullable=False,
        default="#2E7D32"
    )

    mau_phu = db.Column(
        db.String(20),
        nullable=False,
        default="#FFFFFF"
    )

    font_chu = db.Column(
        db.String(100),
        nullable=False,
        default="Roboto"
    )

    banner = db.Column(db.String(500))
    mo_ta = db.Column(db.Text)

    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )

    cua_hang = db.relationship(
        "CuaHang",
        back_populates="cau_hinh_giao_dien"
    )

# ============================================================
# 5. GÓI DỊCH VỤ
# ============================================================

class GoiDichVu(db.Model):
    __tablename__ = "goi_dich_vu"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    ten_goi = db.Column(db.String(100), nullable=False, unique=True)
    mo_ta = db.Column(db.Text)

    gia = db.Column(db.Numeric(14, 2), nullable=False)
    thoi_han_ngay = db.Column(db.Integer, nullable=False)

    # NULL = Không giới hạn
    gioi_han_nhan_vien = db.Column(db.Integer, nullable=True)
    gioi_han_san_pham = db.Column(db.Integer, nullable=True)

    trang_thai = db.Column(
        db.Enum("ACTIVE", "INACTIVE", name="goi_dich_vu_status"),
        nullable=False,
        default="ACTIVE"
    )

    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )

    dang_ky_dich_vus = db.relationship(
        "DangKyDichVu",
        back_populates="goi_dich_vu",
        lazy=True
    )

    __table_args__ = (
        CheckConstraint("gia >= 0", name="ck_goi_gia"),
        CheckConstraint("thoi_han_ngay > 0", name="ck_goi_thoi_han"),
        CheckConstraint(
            "gioi_han_nhan_vien IS NULL OR gioi_han_nhan_vien > 0",
            name="ck_goi_gioi_han_nhan_vien"
        ),
        CheckConstraint(
            "gioi_han_san_pham IS NULL OR gioi_han_san_pham > 0",
            name="ck_goi_gioi_han_san_pham"
        ),
    )

# ============================================================
# 6. ĐĂNG KÝ DỊCH VỤ
# Lưu lịch sử đăng ký của từng cửa hàng
# ============================================================
class DangKyDichVu(db.Model):
    __tablename__ = "dang_ky_dich_vu"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    tai_khoan_saas_id = db.Column(
        db.BigInteger,
        db.ForeignKey("tai_khoan_saas.id"),
        nullable=False
    )

    cua_hang_id = db.Column(
        db.BigInteger,
        db.ForeignKey("cua_hang.id"),
        nullable=True
    )

    goi_dich_vu_id = db.Column(
        db.BigInteger,
        db.ForeignKey("goi_dich_vu.id"),
        nullable=False
    )

    dang_ky_truoc_id = db.Column(
        db.BigInteger,
        db.ForeignKey("dang_ky_dich_vu.id")
    )

    gia_tai_thoi_diem_dang_ky = db.Column(
        db.Numeric(14, 2),
        nullable=False
    )

    thoi_han_ngay_tai_thoi_diem_dang_ky = db.Column(
        db.Integer,
        nullable=False
    )

    ngay_bat_dau = db.Column(db.DateTime)
    ngay_ket_thuc = db.Column(db.DateTime)

    trang_thai = db.Column(
        db.Enum(
            "PENDING",
            "ACTIVE",
            "EXPIRED",
            "CANCELLED",
            "FAILED",
            name="dang_ky_dich_vu_status"
        ),
        nullable=False,
        default="PENDING"
    )

    ly_do_ket_thuc = db.Column(db.String(255))

    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow
    )

    da_thong_bao_ket_qua = db.Column(
        db.Boolean,
        nullable=False,
        default=False
    )

    tai_khoan_saas = db.relationship(
        "TaiKhoanSaaS",
        back_populates="dang_ky_dich_vus"
    )

    cua_hang = db.relationship(
        "CuaHang",
        back_populates="dang_ky_dich_vus"
    )

    goi_dich_vu = db.relationship(
        "GoiDichVu",
        back_populates="dang_ky_dich_vus"
    )

    dang_ky_truoc = db.relationship(
        "DangKyDichVu",
        remote_side=[id],
        foreign_keys=[dang_ky_truoc_id],
        backref=db.backref("dang_ky_ke_tiep", lazy=True)
    )

    thanh_toans = db.relationship(
        "ThanhToan",
        back_populates="dang_ky_dich_vu",
        lazy=True
    )

    __table_args__ = (
        Index("idx_dang_ky_cua_hang", "cua_hang_id"),
        Index("idx_dang_ky_trang_thai", "trang_thai"),
        CheckConstraint(
            "gia_tai_thoi_diem_dang_ky >= 0",
            name="ck_dang_ky_gia"
        ),
    )


# ============================================================
# 7. THANH TOÁN
# ============================================================

class ThanhToan(db.Model):
    __tablename__ = "thanh_toan"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    dang_ky_id = db.Column(
        db.BigInteger,
        db.ForeignKey("dang_ky_dich_vu.id"),
        nullable=False
    )

    ma_giao_dich = db.Column(
        db.String(100),
        nullable=False,
        unique=True
    )

    ma_giao_dich_cong_thanh_toan = db.Column(db.String(150))

    so_tien = db.Column(db.Numeric(14, 2), nullable=False)
    don_vi_tien_te = db.Column(db.String(10), nullable=False, default="VND")

    phuong_thuc = db.Column(db.String(50), nullable=False)

    trang_thai = db.Column(
        db.Enum(
            "PENDING", "SUCCESS", "FAILED",
            name="thanh_toan_status"
        ),
        nullable=False,
        default="PENDING"
    )

    ngay_thanh_toan = db.Column(db.DateTime)
    du_lieu_cong_thanh_toan = db.Column(db.JSON)

    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    dang_ky_dich_vu = db.relationship(
        "DangKyDichVu",
        back_populates="thanh_toans"
    )

    __table_args__ = (
        Index("idx_thanh_toan_dang_ky", "dang_ky_id"),
        Index("idx_thanh_toan_trang_thai", "trang_thai"),
        CheckConstraint("so_tien >= 0", name="ck_thanh_toan_so_tien"),
    )


# ============================================================
# PHÂN HỆ 2: TÀI KHOẢN CỦA TỪNG CỬA HÀNG
# ============================================================

# ============================================================
# 8. USER - BẢNG CHA
# Joined-table inheritance
# ============================================================

class User(UserMixin, db.Model):
    __tablename__ = "user"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    cua_hang_id = db.Column(
        db.BigInteger,
        db.ForeignKey("cua_hang.id"),
        nullable=False
    )

    name = db.Column(db.String(100), nullable=False)
    username = db.Column(db.String(50), nullable=False)
    password = db.Column(db.String(255), nullable=False)

    userRole = db.Column(
        db.Integer,
        nullable=False,
        default=UserRole.KHACH_HANG
    )

    avatar = db.Column(db.String(255))
    email = db.Column(db.String(150))
    dienThoai = db.Column(db.String(20))

    type = db.Column(db.String(20), nullable=False)

    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )

    cua_hang = db.relationship("CuaHang")

    __mapper_args__ = {
        "polymorphic_on": type,
        "polymorphic_identity": "user"
    }

    __table_args__ = (
        UniqueConstraint("cua_hang_id", "username", name="uq_user_store_username"),
        UniqueConstraint("cua_hang_id", "email", name="uq_user_store_email"),
        UniqueConstraint("cua_hang_id", "dienThoai", name="uq_user_store_phone"),
        Index("idx_user_cua_hang", "cua_hang_id"),
    )


# ============================================================
# 9. ADMIN CỬA HÀNG
# ============================================================

class Admin(User):
    __tablename__ = "admin"

    id = db.Column(
        db.BigInteger,
        db.ForeignKey("user.id"),
        primary_key=True
    )

    maAdmin = db.Column(db.String(8), nullable=False)

    __mapper_args__ = {
        "polymorphic_identity": "admin"
    }

    __table_args__ = (
        UniqueConstraint("maAdmin", name="uq_admin_ma_admin"),
    )


# ============================================================
# 10. NHÂN VIÊN
# ============================================================

class NhanVien(User):
    __tablename__ = "nhan_vien"

    id = db.Column(
        db.BigInteger,
        db.ForeignKey("user.id"),
        primary_key=True
    )

    maNhanVien = db.Column(db.String(8), nullable=False)
    chucVu = db.Column(db.String(30), nullable=False, default="Nhân viên")
    ngayVaoLam = db.Column(db.Date)

    trangThai = db.Column(
        db.Boolean,
        nullable=False,
        default=True
    )

    __mapper_args__ = {
        "polymorphic_identity": "nhanVien"
    }

    __table_args__ = (
        UniqueConstraint("maNhanVien", name="uq_nhan_vien_ma"),
    )


# ============================================================
# 11. KHÁCH HÀNG
# ============================================================

class KhachHang(User):
    __tablename__ = "khach_hang"

    id = db.Column(
        db.BigInteger,
        db.ForeignKey("user.id"),
        primary_key=True
    )

    maKhachHang = db.Column(db.String(8), nullable=False)
    gioiTinh = db.Column(db.String(10))
    ngaySinh = db.Column(db.Date)
    diaChi = db.Column(db.String(255))
    ngayDangKy = db.Column(db.DateTime, default=datetime.utcnow)

    trangThai = db.Column(
        db.Boolean,
        nullable=False,
        default=True
    )

    __mapper_args__ = {
        "polymorphic_identity": "khachHang"
    }

    __table_args__ = (
        UniqueConstraint("maKhachHang", name="uq_khach_hang_ma"),
    )


# ============================================================
# PHÂN HỆ 3: QUẢN LÝ SẢN PHẨM
# ============================================================

# ============================================================
# 12. DANH MỤC
# ============================================================

class DanhMuc(db.Model):
    __tablename__ = "danh_muc"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    cua_hang_id = db.Column(
        db.BigInteger,
        db.ForeignKey("cua_hang.id"),
        nullable=False
    )

    maDanhMuc = db.Column(db.String(8), nullable=False)
    tenDanhMuc = db.Column(db.String(100), nullable=False)
    moTa = db.Column(db.Text)

    trangThai = db.Column(
        db.Boolean,
        nullable=False,
        default=True
    )

    sanPhams = db.relationship(
        "SanPham",
        back_populates="danhMuc",
        lazy=True
    )

    __table_args__ = (
        UniqueConstraint("cua_hang_id", "maDanhMuc", name="uq_dm_store_ma"),
        UniqueConstraint("cua_hang_id", "tenDanhMuc", name="uq_dm_store_ten"),
        Index("idx_danh_muc_cua_hang", "cua_hang_id"),
    )


# ============================================================
# 13. THƯƠNG HIỆU
# ============================================================

class ThuongHieu(db.Model):
    __tablename__ = "thuong_hieu"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    cua_hang_id = db.Column(
        db.BigInteger,
        db.ForeignKey("cua_hang.id"),
        nullable=False
    )

    maThuongHieu = db.Column(db.String(8), nullable=False)
    tenThuongHieu = db.Column(db.String(100), nullable=False)

    quocGia = db.Column(db.String(100))
    logo = db.Column(db.String(255))
    moTa = db.Column(db.Text)

    trangThai = db.Column(
        db.Boolean,
        nullable=False,
        default=True
    )

    sanPhams = db.relationship(
        "SanPham",
        back_populates="thuongHieu",
        lazy=True
    )

    __table_args__ = (
        UniqueConstraint("cua_hang_id", "maThuongHieu", name="uq_th_store_ma"),
        UniqueConstraint("cua_hang_id", "tenThuongHieu", name="uq_th_store_ten"),
        Index("idx_thuong_hieu_cua_hang", "cua_hang_id"),
    )


# ============================================================
# 14. SẢN PHẨM
# ============================================================

class SanPham(db.Model):
    __tablename__ = "san_pham"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    cua_hang_id = db.Column(
        db.BigInteger,
        db.ForeignKey("cua_hang.id"),
        nullable=False
    )

    maSanPham = db.Column(db.String(8), nullable=False)
    tenSanPham = db.Column(db.String(150), nullable=False)

    danhMuc_id = db.Column(
        db.BigInteger,
        db.ForeignKey("danh_muc.id"),
        nullable=False
    )

    thuongHieu_id = db.Column(
        db.BigInteger,
        db.ForeignKey("thuong_hieu.id"),
        nullable=False
    )

    giaBan = db.Column(db.Numeric(12, 2), nullable=False)
    giaNhap = db.Column(db.Numeric(12, 2), nullable=False, default=0)

    soLuong = db.Column(db.Integer, nullable=False, default=0)
    tonToiThieu = db.Column(db.Integer, nullable=False, default=0)

    hinhAnh = db.Column(db.String(255))
    moTa = db.Column(db.Text)
    thanhPhan = db.Column(db.Text)
    congDung = db.Column(db.Text)

    trangThai = db.Column(
        db.Boolean,
        nullable=False,
        default=True
    )

    danhMuc = db.relationship(
        "DanhMuc",
        back_populates="sanPhams"
    )

    thuongHieu = db.relationship(
        "ThuongHieu",
        back_populates="sanPhams"
    )

    chiTietDonHangs = db.relationship(
        "ChiTietDonHang",
        back_populates="sanPham",
        lazy=True
    )

    chiTietNhapKhos = db.relationship(
        "ChiTietNhapKho",
        back_populates="sanPham",
        lazy=True
    )

    chiTietXuatKhos = db.relationship(
        "ChiTietXuatKho",
        back_populates="sanPham",
        lazy=True
    )

    hanhVis = db.relationship(
        "HanhVi",
        back_populates="sanPham",
        lazy=True
    )

    __table_args__ = (
        UniqueConstraint("cua_hang_id", "maSanPham", name="uq_sp_store_ma"),
        Index("idx_san_pham_cua_hang", "cua_hang_id"),
        CheckConstraint("giaBan >= 0", name="ck_sp_gia_ban"),
        CheckConstraint("giaNhap >= 0", name="ck_sp_gia_nhap"),
        CheckConstraint("soLuong >= 0", name="ck_sp_so_luong"),
    )


# ============================================================
# 15. NHÀ CUNG CẤP
# ============================================================

class NhaCungCap(db.Model):
    __tablename__ = "nha_cung_cap"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    cua_hang_id = db.Column(
        db.BigInteger,
        db.ForeignKey("cua_hang.id"),
        nullable=False
    )

    maNhaCungCap = db.Column(db.String(8), nullable=False)
    tenNhaCungCap = db.Column(db.String(150), nullable=False)

    dienThoai = db.Column(db.String(20))
    email = db.Column(db.String(150))
    diaChi = db.Column(db.String(255))

    trangThai = db.Column(
        db.Boolean,
        nullable=False,
        default=True
    )

    phieuNhapKhos = db.relationship(
        "NhapKho",
        back_populates="nhaCungCap",
        lazy=True
    )

    __table_args__ = (
        UniqueConstraint("cua_hang_id", "maNhaCungCap", name="uq_ncc_store_ma"),
        Index("idx_ncc_cua_hang", "cua_hang_id"),
    )


# ============================================================
# PHÂN HỆ 4: QUẢN LÝ KHO
# ============================================================

# ============================================================
# 16. PHIẾU NHẬP KHO
# ============================================================

class NhapKho(db.Model):
    __tablename__ = "nhap_kho"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    cua_hang_id = db.Column(
        db.BigInteger,
        db.ForeignKey("cua_hang.id"),
        nullable=False
    )

    maPhieuNhap = db.Column(db.String(10), nullable=False)

    nha_cung_cap_id = db.Column(
        db.BigInteger,
        db.ForeignKey("nha_cung_cap.id"),
        nullable=False
    )

    nhan_vien_id = db.Column(
        db.BigInteger,
        db.ForeignKey("nhan_vien.id"),
        nullable=False
    )

    ngayNhap = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow
    )

    tongTien = db.Column(db.Numeric(14, 2), nullable=False, default=0)
    ghiChu = db.Column(db.Text)

    trangThai = db.Column(
        db.Enum("DRAFT", "COMPLETED", "CANCELLED", name="nhap_kho_status"),
        nullable=False,
        default="DRAFT"
    )

    nhaCungCap = db.relationship(
        "NhaCungCap",
        back_populates="phieuNhapKhos"
    )

    nhanVien = db.relationship("NhanVien")

    chiTiet = db.relationship(
        "ChiTietNhapKho",
        back_populates="nhapKho",
        lazy=True
    )

    __table_args__ = (
        UniqueConstraint("cua_hang_id", "maPhieuNhap", name="uq_nk_store_ma"),
        Index("idx_nhap_kho_cua_hang", "cua_hang_id"),
    )


# ============================================================
# 17. CHI TIẾT NHẬP KHO
# ============================================================

class ChiTietNhapKho(db.Model):
    __tablename__ = "chi_tiet_nhap_kho"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    cua_hang_id = db.Column(
        db.BigInteger,
        db.ForeignKey("cua_hang.id"),
        nullable=False
    )

    nhap_kho_id = db.Column(
        db.BigInteger,
        db.ForeignKey("nhap_kho.id"),
        nullable=False
    )

    san_pham_id = db.Column(
        db.BigInteger,
        db.ForeignKey("san_pham.id"),
        nullable=False
    )

    soLuong = db.Column(db.Integer, nullable=False)
    giaNhap = db.Column(db.Numeric(12, 2), nullable=False)
    thanhTien = db.Column(db.Numeric(14, 2), nullable=False)

    nhapKho = db.relationship(
        "NhapKho",
        back_populates="chiTiet"
    )

    sanPham = db.relationship(
        "SanPham",
        back_populates="chiTietNhapKhos"
    )

    __table_args__ = (
        UniqueConstraint(
            "nhap_kho_id",
            "san_pham_id",
            name="uq_ctnk_phieu_san_pham"
        ),
        CheckConstraint("soLuong > 0", name="ck_ctnk_so_luong"),
        CheckConstraint("giaNhap >= 0", name="ck_ctnk_gia"),
    )


# ============================================================
# 18. PHIẾU XUẤT KHO
# ============================================================

class XuatKho(db.Model):
    __tablename__ = "xuat_kho"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    cua_hang_id = db.Column(
        db.BigInteger,
        db.ForeignKey("cua_hang.id"),
        nullable=False
    )

    maPhieuXuat = db.Column(db.String(10), nullable=False)

    nhan_vien_id = db.Column(
        db.BigInteger,
        db.ForeignKey("nhan_vien.id"),
        nullable=False
    )

    ngayXuat = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow
    )

    lyDo = db.Column(db.String(255))
    ghiChu = db.Column(db.Text)

    trangThai = db.Column(
        db.Enum("DRAFT", "COMPLETED", "CANCELLED", name="xuat_kho_status"),
        nullable=False,
        default="DRAFT"
    )

    nhanVien = db.relationship("NhanVien")

    chiTiet = db.relationship(
        "ChiTietXuatKho",
        back_populates="xuatKho",
        lazy=True
    )

    __table_args__ = (
        UniqueConstraint("cua_hang_id", "maPhieuXuat", name="uq_xk_store_ma"),
        Index("idx_xuat_kho_cua_hang", "cua_hang_id"),
    )


# ============================================================
# 19. CHI TIẾT XUẤT KHO
# ============================================================

class ChiTietXuatKho(db.Model):
    __tablename__ = "chi_tiet_xuat_kho"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    cua_hang_id = db.Column(
        db.BigInteger,
        db.ForeignKey("cua_hang.id"),
        nullable=False
    )

    xuat_kho_id = db.Column(
        db.BigInteger,
        db.ForeignKey("xuat_kho.id"),
        nullable=False
    )

    san_pham_id = db.Column(
        db.BigInteger,
        db.ForeignKey("san_pham.id"),
        nullable=False
    )

    soLuong = db.Column(db.Integer, nullable=False)

    xuatKho = db.relationship(
        "XuatKho",
        back_populates="chiTiet"
    )

    sanPham = db.relationship(
        "SanPham",
        back_populates="chiTietXuatKhos"
    )

    __table_args__ = (
        UniqueConstraint(
            "xuat_kho_id",
            "san_pham_id",
            name="uq_ctxk_phieu_san_pham"
        ),
        CheckConstraint("soLuong > 0", name="ck_ctxk_so_luong"),
    )


# ============================================================
# PHÂN HỆ 5: QUẢN LÝ ĐƠN HÀNG
# ============================================================

# ============================================================
# 20. ĐƠN HÀNG
# ============================================================

class DonHang(db.Model):
    __tablename__ = "don_hang"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    cua_hang_id = db.Column(
        db.BigInteger,
        db.ForeignKey("cua_hang.id"),
        nullable=False
    )

    maDonHang = db.Column(db.String(12), nullable=False)

    khach_hang_id = db.Column(
        db.BigInteger,
        db.ForeignKey("khach_hang.id"),
        nullable=False
    )

    nhan_vien_id = db.Column(
        db.BigInteger,
        db.ForeignKey("nhan_vien.id"),
        nullable=True
    )

    ngayDat = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow
    )

    tongTien = db.Column(db.Numeric(14, 2), nullable=False, default=0)

    trangThai = db.Column(
        db.String(30),
        nullable=False,
        default="ChoXacNhan"
    )

    diaChiGiao = db.Column(db.String(255))
    ghiChu = db.Column(db.Text)

    phuongThucThanhToan = db.Column(
        db.String(30),
        nullable=False
    )

    trangThaiThanhToan = db.Column(
        db.String(30),
        nullable=False,
        default="ChuaThanhToan"
    )

    ngayThanhToan = db.Column(db.DateTime)

    khachHang = db.relationship(
        "KhachHang",
        backref=db.backref("donHangs", lazy=True)
    )

    nhanVien = db.relationship(
        "NhanVien",
        backref=db.backref("donHangs", lazy=True)
    )

    chiTietDonHangs = db.relationship(
        "ChiTietDonHang",
        back_populates="donHang",
        lazy=True
    )

    __table_args__ = (
        UniqueConstraint("cua_hang_id", "maDonHang", name="uq_dh_store_ma"),
        Index("idx_don_hang_cua_hang", "cua_hang_id"),
        Index("idx_don_hang_ngay_dat", "ngayDat"),
        Index("idx_don_hang_trang_thai", "trangThai"),
        CheckConstraint("tongTien >= 0", name="ck_dh_tong_tien"),
    )


# ============================================================
# 21. CHI TIẾT ĐƠN HÀNG
# ============================================================

class ChiTietDonHang(db.Model):
    __tablename__ = "chi_tiet_don_hang"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    cua_hang_id = db.Column(
        db.BigInteger,
        db.ForeignKey("cua_hang.id"),
        nullable=False
    )

    don_hang_id = db.Column(
        db.BigInteger,
        db.ForeignKey("don_hang.id"),
        nullable=False
    )

    san_pham_id = db.Column(
        db.BigInteger,
        db.ForeignKey("san_pham.id"),
        nullable=False
    )

    soLuong = db.Column(db.Integer, nullable=False)
    donGia = db.Column(db.Numeric(12, 2), nullable=False)
    thanhTien = db.Column(db.Numeric(14, 2), nullable=False)

    donHang = db.relationship(
        "DonHang",
        back_populates="chiTietDonHangs"
    )

    sanPham = db.relationship(
        "SanPham",
        back_populates="chiTietDonHangs"
    )

    __table_args__ = (
        UniqueConstraint(
            "don_hang_id",
            "san_pham_id",
            name="uq_ctdh_don_san_pham"
        ),
        CheckConstraint("soLuong > 0", name="ck_ctdh_so_luong"),
        CheckConstraint("donGia >= 0", name="ck_ctdh_don_gia"),
    )


# ============================================================
# PHÂN HỆ 6: PHÂN TÍCH HÀNH VI KHÁCH HÀNG
# ============================================================

# ============================================================
# 22. HÀNH VI
# ============================================================

class HanhVi(db.Model):
    __tablename__ = "hanh_vi"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    cua_hang_id = db.Column(
        db.BigInteger,
        db.ForeignKey("cua_hang.id"),
        nullable=False
    )

    maHanhVi = db.Column(db.String(10), nullable=False)

    userId = db.Column(
        db.BigInteger,
        db.ForeignKey("user.id"),
        nullable=True
    )

    maSanPham_id = db.Column(
        db.BigInteger,
        db.ForeignKey("san_pham.id"),
        nullable=False
    )

    loaiHanhVi = db.Column(
        db.String(30),
        nullable=False
    )

    thoiGian = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow
    )

    du_lieu_bo_sung = db.Column(db.JSON)

    user = db.relationship(
        "User",
        backref=db.backref("hanhVis", lazy=True)
    )

    sanPham = db.relationship(
        "SanPham",
        back_populates="hanhVis"
    )

    __table_args__ = (
        UniqueConstraint("cua_hang_id", "maHanhVi", name="uq_hv_store_ma"),
        Index("idx_hanh_vi_cua_hang", "cua_hang_id"),
        Index("idx_hanh_vi_user", "userId"),
        Index("idx_hanh_vi_san_pham", "maSanPham_id"),
        Index("idx_hanh_vi_thoi_gian", "thoiGian"),
    )
