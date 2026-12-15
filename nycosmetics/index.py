import datetime
import math
import random
import re
import cloudinary
import cloudinary.uploader
from datetime import datetime
from flask import render_template, session, request, jsonify, redirect, url_for, current_app, flash, g, abort
from flask_login import current_user, login_user, logout_user, login_required
from flask_mail import Message
from werkzeug.security import generate_password_hash
from nycosmetics import app, db, dao, login, mail
from nycosmetics.dao import restore_order_stock, get_allowed_order_statuses, upload_product_image
from nycosmetics.models import DonHang, ChiTietDonHang, UserRole, User, NhanVien, Admin, SanPham, DanhMuc, ThuongHieu
from nycosmetics.data_mining.recommendation_service import get_recommendations

otp_storage = {}

def register_routes(app):
    # Moi cua hang dung chung codebase nhung co URL rieng theo slug:
    # /<store_slug>/..., vi du /nycosmetics/login.
    def tenant_route(rule, **options):
        def decorator(view_func):
            # Dang ky route co tenant slug; khong dang ky route cua hang o root.
            prefixed_rule = f"/<store_slug>{rule}" if rule != "/" else "/<store_slug>/"
            return app.route(prefixed_rule, **options)(view_func)
        return decorator


    @app.url_value_preprocessor
    def resolve_store_slug(endpoint, values):
        # Lấy slug từ URL, ví dụ thucpham888.
        store_slug = (values or {}).pop("store_slug", None)
        if not store_slug:
            g.cua_hang_id = None
            g.cua_hang = None
            return
        store = dao.get_store_by_slug(store_slug)

        if not store or store.trang_thai not in ("ACTIVE", "READ_ONLY"):
            abort(404)
        g.cua_hang = store
        g.cua_hang_id = store.id

    @app.before_request
    def prevent_cross_store_session():
        """Khong cho tai khoan SaaS/Platform hoac tenant khac vao storefront."""
        store_id = getattr(g, 'cua_hang_id', None)
        if store_id is None or not current_user.is_authenticated:
            return

        user_store_id = getattr(current_user, 'cua_hang_id', None)
        # Storefront chi chap nhan tai khoan User thuoc dung cua hang.
        # AdminNYSaaS/TaiKhoanSaaS khong co cua_hang_id nen cung bi tu choi.
        if user_store_id is None or int(user_store_id) != int(store_id):
            logout_user()
            session.clear()
            abort(403)

    @app.url_defaults
    def inject_store_slug(endpoint, values):
        # Không tự động thêm store_slug vào các Blueprint hệ thống
        excluded_prefixes = (
            "static",
            "public.",
            "nysaas.",
            "platform_admin."
        )

        if endpoint == "static" or endpoint.startswith(excluded_prefixes):
            return

        store = getattr(g, "cua_hang", None)

        if store is None:
            return

        if values is not None and "store_slug" not in values:
            values["store_slug"] = store.slug

    @app.context_processor
    def inject_store_theme():
        cua_hang = getattr(g, "cua_hang", None)

        cau_hinh = None
        if cua_hang:
            cau_hinh = cua_hang.cau_hinh_giao_dien

        return {
            "cau_hinh_giao_dien": cau_hinh
        }

    # TRANG CHỦ CỬA HÀNG
    @tenant_route("/")
    def index():
        page = request.args.get("page", 1, type=int)
        cate_id = request.args.get("category_id")
        brand_id = request.args.get("brand_id")
        kw = request.args.get("kw")

        categories = dao.load_categories()
        brands = dao.load_brands()

        page_size = 8

        products = dao.load_products(
            kw=kw,
            cate_id=cate_id,
            brand_id=brand_id,
            page=page,
            page_size=page_size,
            active_only=True
        )

        total_products = dao.count_product(
            cate_id=cate_id,
            brand_id=brand_id,
            kw=kw,
            active_only=True
        )

        total_pages = math.ceil(total_products / page_size)

        cart = session.get("cart", {})
        total_quantity = sum(
            int(item["quantity"])
            for item in cart.values()
        )

        return render_template(
            "customer/customer.html",
            categories=categories,
            brands=brands,
            products=products,
            pages=total_pages,
            current_page=page,
            total_products=total_products,
            total_quantity=total_quantity
        )

    @tenant_route("/product/<string:product_name>")
    def product_detail(product_name):
        product = dao.get_product_by_name(product_name)

        if not product:
            return "Không tìm thấy sản phẩm!", 404

        if not product.trangThai:
            return "Sản phẩm này đã ngừng kinh doanh.", 404

        recommended_products = get_recommendations(
            ma_san_pham=product.maSanPham,
            user_id=current_user.id if current_user.is_authenticated else None,
            limit=4
        )

        user_id = (current_user.id
            if current_user.is_authenticated
            else None
        )

        # Ghi nhận hành vi XEM
        if user_id is not None:
            dao.add_behavior(current_user.id, product.maSanPham,"XEM")

        cart = session.get("cart", {})

        total_quantity = sum(
            int(item.get("quantity", 0))
            for item in cart.values()
        )

        return render_template(
            "customer/product_detail.html",
            product=product,
            recommended_products=recommended_products,
            total_quantity=total_quantity
        )

    # LOGIN
    @tenant_route("/login", methods=['GET', 'POST'])
    def user_login():
        if current_user.is_authenticated:
            return redirect(url_for('admin') if int(current_user.userRole) in [1, 2] else url_for('index'))
        err_msg = None
        if request.method == 'POST':
            user = dao.auth_user(request.form.get("role"), request.form.get("username"), request.form.get("password"))
            if user:
                login_user(user)
                return redirect(url_for('admin') if int(user.userRole) in [1, 2] else url_for('index'))
            err_msg = "Sai tài khoản hoặc mật khẩu!"
        return render_template("login.html", err_msg=err_msg)

    @tenant_route("/register", methods=['get', 'post'])
    def register():
        err_msg = None
        current_date = datetime.now().strftime("%Y-%m-%d")

        if request.method.__eq__("POST"):
            name = request.form.get("name")
            username = request.form.get("username")
            password = request.form.get("password")
            confirm = request.form.get("confirm")
            email = request.form.get("email")
            dienThoai = request.form.get("dienThoai")
            gioiTinh = request.form.get("gioiTinh")
            ngaySinh = request.form.get("ngaySinh")
            diaChi = request.form.get("diaChi")
            avatar = request.files.get("avatar")

            password_pattern = r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[@$!%*?&])[A-Za-z\d@$!%*?&]{8,}$"

            ngaySinhDate = None
            if ngaySinh:
                try:
                    ngaySinhDate = datetime.strptime(ngaySinh, "%Y-%m-%d").date()
                except ValueError:
                    ngaySinhDate = None

            if not name or not name.strip():
                err_msg = "Họ tên không được để trống!"
            elif not username or not username.strip():
                err_msg = "Tên tài khoản không được để trống!"
            elif not email or not email.strip():
                err_msg = "Email không được để trống!"
            elif not dienThoai or not dienThoai.strip():
                err_msg = "Số điện thoại không được để trống!"
            elif not diaChi or not diaChi.strip():
                err_msg = "Địa chỉ không được để trống!"
            elif " " in username:
                err_msg = "Tên tài khoản không được chứa khoảng trắng!"
            elif not re.match("^[A-Za-z0-9]+$", username):
                err_msg = "Tên tài khoản không được chứa ký tự đặc biệt!"
            elif dao.check_username_exists(username):
                err_msg = "Tên đăng nhập này đã tồn tại! Vui lòng chọn tên khác."
            elif dao.check_phone_exists(dienThoai):
                err_msg = "Số điện thoại này đã tồn tại! Vui lòng chọn số điện thoại khác."
            elif not re.match(password_pattern, password):
                err_msg = ("Mật khẩu phải có ít nhất 8 ký tự. Gồm chữ hoa, chữ thường, số, ký tự đặc biệt.")
            elif not password.__eq__(confirm):
                err_msg = "Mật khẩu không khớp!"
            elif not re.match(r"[^@]+@[^@]+\.[^@]+", email):
                err_msg = "Định dạng email không hợp lệ!"
            elif dao.check_email_exists(email):
                err_msg = "Email này đã được sử dụng!"
            elif dienThoai and not re.match(r"^0\d{9,10}$", dienThoai):
                err_msg = "Số điện thoại không hợp lệ!"
            elif ngaySinh and ngaySinhDate is None:
                err_msg = "Ngày sinh không hợp lệ!"
            else:
                path_file = None
                if avatar:
                    try:
                        res = cloudinary.uploader.upload(avatar)
                        path_file = res["secure_url"]
                    except Exception as e:
                        print("Lỗi upload avatar:", e)
                        err_msg = ("Không thể tải ảnh đại diện!")
                if not err_msg:
                    try:
                        dao.add_user(name=name, username=username, password=password, email=email, dienThoai=dienThoai,
                                     avatar=path_file, gioiTinh=gioiTinh, ngaySinh=ngaySinhDate, diaChi=diaChi)
                        return redirect(url_for('user_login'))

                    except Exception as e:
                        print("Lỗi đăng ký:", e)
                        db.session.rollback()
                        err_msg = "Hệ thống đang có lỗi! Vui lòng quay lại sau!"
        return render_template("register.html", err_msg=err_msg, current_date=current_date)

    @tenant_route('/logout')
    def user_logout():
        logout_user()
        return redirect(url_for('index'))

    @tenant_route('/api/send-otp', methods=['POST'])
    def send_otp():
        data = request.json
        username = data.get('username')
        email = data.get('email')

        # 1. Kiểm tra thông tin khớp trong DB
        user = dao.get_user(username, email)

        if not user:
            return jsonify({
                "success": False,
                "message": "Thông tin không khớp! Kiểm tra lại Username hoặc Email"
            })

        try:
            # 2. Tạo mã OTP ngẫu nhiên 6 số
            otp_code = str(random.randint(100000, 999999))

            # 3. Lưu vào bộ nhớ tạm để kiểm tra sau này (dùng email làm key)
            otp_storage[email] = otp_code

            # Lấy đối tượng mail từ current_app
            mail = current_app.extensions.get('mail')

            if not mail:
                # Nếu vẫn không thấy, tự tạo mock object
                from flask_mail import Mail
                mail = Mail(current_app)

            # 4. Soạn thảo và gửi Email
            msg = Message(
                subject='[NYCosmetics] Mã xác thực OTP đặt lại mật khẩu',
                recipients=[email],
                body=f"Chào {user.name},\n\nMã OTP để đặt lại mật khẩu của bạn là: {otp_code}\n\nMã này sẽ hết hạn khi bạn đóng trình duyệt. Vui lòng không chia sẻ mã này cho ai."
            )
            mail.send(msg)

            return jsonify({"success": True, "message": "OTP đã được gửi! Bạn kiểm tra hòm thư nhé."})

        except Exception as e:
            print(f"Lỗi gửi mail: {str(e)}")
            return jsonify({"success": False, "message": "Lỗi hệ thống khi gửi mail. Thử lại sau nhé!"})

    # Api xác nhận OTP và đổi mật khẩu
    @tenant_route('/api/verify-reset', methods=['POST'])
    def verify_reset():
        data = request.get_json()
        email = data.get('email')
        otp_input = data.get('otp')
        new_password = data.get('new_password')
        password_pattern = r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[@$!%*?&])[A-Za-z\d@$!%*?&]{8,}$"

        # 1. Kiểm tra OTP
        # Nếu email không có trong kho hoặc OTP sai
        if email not in otp_storage or otp_storage[email] != otp_input:
            return jsonify({'success': False, 'message': 'Mã OTP không đúng hoặc đã hết hạn!'})
        if not re.match(password_pattern, new_password):
            return jsonify({
                "success": False,
                "message": "Mật khẩu phải có ít nhất 8 ký tự, gồm chữ hoa, chữ thường, số và ký tự đặc biệt."
            })

        # 2. Gọi DAO cập nhật mật khẩu mới
        if dao.update_password(email, new_password):
            # 3. Xóa OTP sau khi dùng xong để bảo mật
            del otp_storage[email]
            return jsonify({'success': True, 'message': 'Đổi mật khẩu thành công! Hãy đăng nhập lại.'})
        else:
            return jsonify({'success': False, 'message': 'Lỗi hệ thống khi cập nhật mật khẩu.'})

    @tenant_route("/cart")
    @login_required
    def cart():
        cart = session.get("cart", {})

        total_quantity = sum(
            item["quantity"]
            for item in cart.values()
        )

        total_price = sum(
            item["price"] * item["quantity"]
            for item in cart.values()
        )

        return render_template(
            "customer/cart.html",
            cart=cart,
            total_quantity=total_quantity,
            total_price=total_price
        )

    @tenant_route("/api/cart", methods=["POST"])
    def add_to_cart():
        if not current_user.is_authenticated:
            return jsonify({
                "status": 401,
                "message": "Vui lòng đăng nhập để thêm sản phẩm vào giỏ hàng!"
            }), 401

        data = request.get_json(silent=True) or {}

        maSanPham = data.get("maSanPham")

        if maSanPham is None or str(maSanPham).strip() == "":
            return jsonify({
                "status": 400,
                "message": "Không tìm thấy sản phẩm!"
            }), 400

        maSanPham = str(maSanPham).strip()

        product = SanPham.query.filter(
            SanPham.maSanPham == maSanPham
        ).first()

        if not product:
            return jsonify({
                "status": 404,
                "message": "Sản phẩm không tồn tại!"
            }), 404

        if not product.trangThai:
            return jsonify({
                "status": 400,
                "message": "Sản phẩm này đã ngừng kinh doanh!"
            }), 400

        if product.soLuong <= 0:
            return jsonify({
                "status": 400,
                "message": "Sản phẩm đã hết hàng!"
            }), 400

        cart = session.get("cart", {})

        if maSanPham in cart:

            current_quantity = cart[maSanPham]["quantity"]

            if current_quantity >= product.soLuong:
                return jsonify({
                    "status": 400,
                    "message": "Số lượng sản phẩm trong giỏ đã đạt giới hạn tồn kho!"
                }), 400

            cart[maSanPham]["quantity"] += 1

        else:

            cart[maSanPham] = {
                "id": product.maSanPham,
                "name": product.tenSanPham,
                "price": float(product.giaBan),
                "image": product.hinhAnh,
                "category_id": product.danhMuc_id,
                "quantity": 1
            }

        session["cart"] = cart
        session.modified = True

        total_quantity = sum(
            int(item["quantity"])
            for item in cart.values()
        )

        total_price = sum(
            float(item["price"]) * int(item["quantity"])
            for item in cart.values()
        )

        # LƯU HÀNH VI
        try:
            dao.add_behavior(
                current_user.id,
                maSanPham,
                "THEM_GIO_HANG"
            )
        except Exception as e:
            print("Lỗi ghi nhận hành vi thêm giỏ hàng:", repr(e))

        return jsonify({
            "status": 200,
            "message": "Đã thêm sản phẩm vào giỏ hàng!",
            "total_quantity": total_quantity,
            "total_price": total_price
        })


    @tenant_route("/api/cart/<ma_san_pham>", methods=["PUT"])
    @login_required
    def update_cart(ma_san_pham):
        data = request.get_json(silent=True) or {}
        cart = session.get("cart", {})

        ma_san_pham = str(ma_san_pham)

        if ma_san_pham not in cart:
            return jsonify({
                "success": False,
                "message": "Sản phẩm không tồn tại trong giỏ hàng!"
            }), 404

        try:
            quantity = int(data.get("quantity"))
        except (ValueError, TypeError):
            return jsonify({
                "success": False,
                "message": "Số lượng không hợp lệ!"
            }), 400

        if quantity < 1:
            return jsonify({
                "success": False,
                "message": "Số lượng phải lớn hơn 0!"
            }), 400

        product = SanPham.query.filter_by(
            maSanPham=ma_san_pham
        ).first()

        if not product:
            return jsonify({
                "success": False,
                "message": "Không tìm thấy sản phẩm!"
            }), 404

        if not product.trangThai:
            return jsonify({
                "success": False,
                "message": "Sản phẩm đã ngừng kinh doanh!"
            }), 400

        if quantity > int(product.soLuong or 0):
            return jsonify({
                "success": False,
                "message": f"Số lượng vượt quá tồn kho ({product.soLuong})!"
            }), 400

        cart[ma_san_pham]["quantity"] = quantity
        session["cart"] = cart
        session.modified = True

        total_quantity = sum(
            int(item["quantity"]) for item in cart.values()
        )
        total_price = sum(
            float(item["price"]) * int(item["quantity"])
            for item in cart.values()
        )

        return jsonify({
            "success": True,
            "message": "Đã cập nhật giỏ hàng!",
            "total_quantity": total_quantity,
            "total_price": total_price
        })



    @tenant_route("/api/cart/<ma_san_pham>", methods=["DELETE"])
    @login_required
    def delete_cart(ma_san_pham):
        cart = session.get("cart", {})
        ma_san_pham = str(ma_san_pham)

        if ma_san_pham not in cart:
            return jsonify({
                "success": False,
                "message": "Sản phẩm không tồn tại trong giỏ hàng!"
            }), 404

        del cart[ma_san_pham]
        session["cart"] = cart
        session.modified = True

        total_quantity = sum(
            int(item["quantity"]) for item in cart.values()
        )
        total_price = sum(
            float(item["price"]) * int(item["quantity"])
            for item in cart.values()
        )

        return jsonify({
            "success": True,
            "total_quantity": total_quantity,
            "total_price": total_price
        })

    @tenant_route("/api/checkout", methods=["POST"])
    @login_required
    def checkout():
        data = request.get_json()
        name = data.get("name")
        phone = data.get("phone")
        address = data.get("address")
        payment_method = data.get("payment_method")
        cart = session.get("cart", {})

        if not cart:
            return jsonify({
                "status": 400,
                "message": "Giỏ hàng đang trống!"
            })

        # KIỂM TRA SẢN PHẨM TRƯỚC KHI ĐẶT HÀNG
        for item in cart.values():

            product = dao.get_product_by_id(
                item["id"]
            )

            if not product:
                return jsonify({
                    "status": 404,
                    "message": "Một sản phẩm trong giỏ không còn tồn tại!"
                }), 404

            # ĐÃ NGỪNG KINH DOANH
            if not product.trangThai:
                return jsonify({
                    "status": 400,
                    "message": (
                        f"Sản phẩm '{product.tenSanPham}' "
                        "đã ngừng kinh doanh!"
                    )
                }), 400

            # HẾT HÀNG
            if product.soLuong <= 0:
                return jsonify({
                    "status": 400,
                    "message": (
                        f"Sản phẩm '{product.tenSanPham}' "
                        "đã hết hàng!"
                    )
                }), 400

            # KHÔNG ĐỦ SỐ LƯỢNG
            if int(item["quantity"]) > product.soLuong:
                return jsonify({
                    "status": 400,
                    "message": (
                        f"Sản phẩm '{product.tenSanPham}' "
                        f"chỉ còn {product.soLuong} sản phẩm!"
                    )
                }), 400

        if payment_method not in [
            "ShipCOD",
            "ThanhToanTaiCuaHang",
            "ChuyenKhoan"
        ]:
            return jsonify({
                "status": 400,
                "message": "Phương thức thanh toán không hợp lệ!"
            })

        try:
            ma_don_hang = dao.generate_order_code()
            tong_tien = 0

            for item in cart.values():
                tong_tien += (float(item["price"]) * int(item["quantity"]))

            # TẠO ĐƠN HÀNG
            don_hang = DonHang(
                cua_hang_id=g.cua_hang.id,
                maDonHang=ma_don_hang,
                khach_hang_id=current_user.id,
                ngayDat=datetime.now(),
                tongTien=tong_tien,
                trangThai="ChoXacNhan",
                diaChiGiao=address,
                phuongThucThanhToan=payment_method,
                trangThaiThanhToan="ChuaThanhToan"
            )
            db.session.add(don_hang)

            # CHI TIẾT ĐƠN HÀNG
            for item in cart.values():
                product = dao.get_product_by_id(item["id"], g.cua_hang.id)

                if not product:
                    raise Exception(
                        f"Không tìm thấy sản phẩm {item['id']}!"
                    )
                so_luong = int(item["quantity"])
                don_gia = float(item["price"])

                chi_tiet = ChiTietDonHang(
                    cua_hang_id=g.cua_hang.id,
                    don_hang_id=don_hang.id,
                    san_pham_id=product.id,
                    soLuong=so_luong,
                    donGia=don_gia,
                    thanhTien=don_gia * so_luong
                )

            db.session.add(chi_tiet)
            db.session.commit()

            # XÓA GIỎ HÀNG
            session.pop("cart", None)

            # TRẢ KẾT QUẢ
            if payment_method == "ChuyenKhoan":
                return jsonify({
                    "status": 200,
                    "message": "Đặt hàng thành công!",
                    "maDonHang": ma_don_hang,
                    "redirect": url_for(
                        "payment",
                        ma_don_hang=ma_don_hang
                    )
                })

            return jsonify({
                "status": 200,
                "message": "Đặt hàng thành công!",
                "maDonHang": ma_don_hang,
                "redirect": url_for("index")
            })

        except Exception as e:
            print("Lỗi hệ thống:", e)
            db.session.rollback()
            return jsonify({
                "status": 500,
                "message": "Không thể tạo đơn hàng!"
            })

    @tenant_route("/payment/<ma_don_hang>")
    @login_required
    def payment(ma_don_hang):
        don_hang = dao.get_order_by_id(ma_don_hang)

        if not don_hang:
            return redirect(url_for("index"))

        if don_hang.phuongThucThanhToan != "ChuyenKhoan":
            return redirect(url_for("index"))

        bank_id = app.config["BANK_ID"]
        bank_account = app.config["BANK_ACCOUNT"]
        bank_account_name = app.config["BANK_ACCOUNT_NAME"]

        noi_dung = f"Thanh toan don hang {don_hang.maDonHang} NYCosmetics"

        qr_url = (
            f"https://img.vietqr.io/image/"
            f"{bank_id}-{bank_account}-compact2.png"
            f"?amount={int(don_hang.tongTien)}"
            f"&addInfo={noi_dung}"
            f"&accountName={bank_account_name}"
        )

        return render_template(
            "customer/payment.html",
            don_hang=don_hang,
            qr_url=qr_url,
            noi_dung=noi_dung
        )

    @tenant_route(
        "/api/orders/<ma_don_hang>/cancel",
        methods=["POST"]
    )
    @login_required
    def cancel_order(ma_don_hang):

        order = DonHang.query.filter(
            DonHang.maDonHang == ma_don_hang,
            DonHang.khach_hang_id == current_user.id,
            DonHang.cua_hang_id == g.cua_hang.id
        ).first()

        if not order:
            return {
                "success": False,
                "message": "Không tìm thấy đơn hàng!"
            }, 404

        if order.trangThai not in (
                "ChoXacNhan",
                "DaXacNhan"
        ):
            return {
                "success": False,
                "message": "Đơn hàng không thể hủy!"
            }, 400

        order.trangThai = "DaHuy"

        db.session.commit()

        return {
            "success": True,
            "message": "Đã hủy đơn hàng thành công!"
        }


    @tenant_route("/lich-su-mua-hang")
    @login_required
    def purchase_history():

        orders = DonHang.query.filter(
            DonHang.khach_hang_id == current_user.id,
            DonHang.cua_hang_id == g.cua_hang.id
        ).order_by(
            DonHang.ngayDat.desc()
        ).all()

        return render_template(
            "customer/lich_su_mua_hang.html",
            orders=orders
        )

    @tenant_route("/chi-tiet-don-hang/<ma_don_hang>")
    @login_required
    def order_detail(ma_don_hang):

        order = DonHang.query.filter(
            DonHang.maDonHang == ma_don_hang,
            DonHang.khach_hang_id == current_user.id,
            DonHang.cua_hang_id == g.cua_hang.id
        ).first()

        if not order:
            flash(
                "Không tìm thấy đơn hàng!",
                "danger"
            )
            return redirect(
                url_for("purchase_history")
            )

        return render_template(
            "customer/chi_tiet_don.html",
            order=order
        )

    # =========================================================
    # ADMIN - THỐNG KÊ BÁO CÁO
    # =========================================================

    @tenant_route("/admin")
    @login_required
    def admin():
        if int(current_user.userRole) not in [1, 2]:
            return "Bạn không có quyền truy cập", 403

        period = request.args.get(
            "period",
            "7days"
        )

        start_date_string = request.args.get(
            "start_date",
            ""
        )

        end_date_string = request.args.get(
            "end_date",
            ""
        )

        # CUSTOM DATE
        start_date = None
        end_date = None

        if period == "custom":

            try:
                if start_date_string:
                    start_date = datetime.strptime(
                        start_date_string,
                        "%Y-%m-%d"
                    ).date()

                if end_date_string:
                    end_date = datetime.strptime(
                        end_date_string,
                        "%Y-%m-%d"
                    ).date()

            except ValueError:

                start_date = None
                end_date = None

        # XÁC ĐỊNH KHOẢNG THỜI GIAN
        start_date, end_date = (
            dao.get_report_date_range(
                period=period,
                start_date=start_date,
                end_date=end_date
            )
        )

        # KPI
        statistics = dao.get_dashboard_statistics(
            start_date=start_date,
            end_date=end_date
        )

        # DOANH THU THEO NGÀY
        revenue_data = dao.get_revenue_by_date(
            start_date,
            end_date
        )

        # TRẠNG THÁI ĐƠN
        order_status_data = (
            dao.get_order_status_statistics(
                start_date,
                end_date
            )
        )

        # TOP SẢN PHẨM
        top_products = dao.get_top_products_report(
            start_date,
            end_date,
            limit=10
        )

        # TỒN KHO THẤP
        low_stock_products = (
            dao.get_low_stock_products(
                limit=10
            )
        )

        low_stock_count = (
            SanPham.query.filter(
                SanPham.trangThai == True,
                SanPham.soLuong <= SanPham.tonToiThieu
            ).count()
        )

        # DANH MỤC
        category_data = dao.get_category_report(
            start_date,
            end_date
        )

        # KHÁCH HÀNG
        customer_statistics = (
            dao.get_customer_report(
                start_date,
                end_date
            )
        )

        top_customers = dao.get_top_customers(
            start_date,
            end_date,
            limit=10
        )

        # HÀNH VI
        behavior_data = dao.get_behavior_report(
            start_date,
            end_date
        )

        most_viewed_products = (
            dao.get_most_viewed_products(
                start_date,
                end_date,
                limit=10
            )
        )

        # THANH TOÁN
        payment_data = dao.get_payment_statistics(
            start_date,
            end_date
        )

        # ĐƠN HỦY
        cancelled_orders = (
            dao.get_cancelled_orders(
                start_date,
                end_date,
                limit=10
            )
        )

        # ĐƠN HÀNG GẦN NHẤT
        recent_orders = dao.get_recent_orders(
            limit=10
        )

        # APRIORI
        association_rules = (
            dao.get_association_rule_report(
                limit=10
            )
        )

        return render_template(
            "admin/admin.html",

            # Bộ lọc
            selected_period=period,
            start_date=start_date.strftime(
                "%Y-%m-%d"
            ),
            end_date=end_date.strftime(
                "%Y-%m-%d"
            ),

            # KPI
            statistics=statistics,

            # Biểu đồ
            revenue_data=revenue_data,
            order_status_data=order_status_data,
            category_data=category_data,
            payment_data=payment_data,
            behavior_data=behavior_data,

            # Bảng
            top_products=top_products,
            low_stock_products=low_stock_products,
            top_customers=top_customers,
            most_viewed_products=most_viewed_products,
            cancelled_orders=cancelled_orders,
            recent_orders=recent_orders,

            # Customer
            customer_statistics=customer_statistics,

            # Apriori
            association_rules=association_rules,

            # Sidebar
            low_stock_count=low_stock_count
        )

    @tenant_route("/admin/tai-khoan")
    @login_required
    def account_management():
        if current_user.userRole != UserRole.ADMIN:
            flash(
                "Bạn không có quyền truy cập!",
                "danger"
            )

            return redirect(
                url_for("admin")
            )

        page = request.args.get(
            "page",
            1,
            type=int
        )

        q = request.args.get(
            "q",
            ""
        ).strip()

        role = request.args.get(
            "role",
            ""
        ).strip()

        page_size = 5

        pagination = dao.load_accounts(
            q=q,
            role=role,
            page=page,
            page_size=page_size
        )

        users = pagination.items

        total_users = pagination.total

        total_pages = pagination.pages

        return render_template(
            "admin/quan_ly_tai_khoan.html",
            users=users,
            q=q,

            current_role=role,

            current_page=page,

            total_users=total_users,

            total_pages=total_pages
        )

    @tenant_route(
        "/admin/tai-khoan/them",
        methods=["GET", "POST"]
    )
    @login_required
    def them_tai_khoan():

        if current_user.userRole != UserRole.ADMIN:
            flash(
                "Bạn không có quyền thực hiện chức năng này!",
                "danger"
            )

            return redirect(
                url_for("account_management")
            )

        if request.method == "POST":

            name = request.form.get(
                "name",
                ""
            ).strip()

            username = request.form.get(
                "username",
                ""
            ).strip()

            password = request.form.get(
                "password",
                ""
            )

            email = request.form.get(
                "email",
                ""
            ).strip()

            dien_thoai = request.form.get(
                "dienThoai",
                ""
            ).strip()

            role = request.form.get(
                "role",
                ""
            ).strip()

            # =========================
            # KIỂM TRA DỮ LIỆU
            # =========================

            if not name:
                flash(
                    "Vui lòng nhập họ tên!",
                    "danger"
                )

                return redirect(
                    url_for("them_tai_khoan")
                )

            if not username:
                flash(
                    "Vui lòng nhập username!",
                    "danger"
                )

                return redirect(
                    url_for("them_tai_khoan")
                )

            if not password:
                flash(
                    "Vui lòng nhập mật khẩu!",
                    "danger"
                )

                return redirect(
                    url_for("them_tai_khoan")
                )

            if role not in [
                "admin",
                "nhanVien"
            ]:
                flash(
                    "Loại tài khoản không hợp lệ!",
                    "danger"
                )

                return redirect(
                    url_for("them_tai_khoan")
                )

            # =========================
            # KIỂM TRA TRÙNG
            # =========================

            if User.query.filter_by(
                    username=username
            ).first():
                flash(
                    "Username đã tồn tại!",
                    "danger"
                )

                return redirect(
                    url_for("them_tai_khoan")
                )

            if email:

                if User.query.filter_by(
                        email=email
                ).first():
                    flash(
                        "Email đã tồn tại!",
                        "danger"
                    )

                    return redirect(
                        url_for("them_tai_khoan")
                    )

            if dien_thoai:

                if User.query.filter_by(
                        dienThoai=dien_thoai
                ).first():
                    flash(
                        "Số điện thoại đã tồn tại!",
                        "danger"
                    )

                    return redirect(
                        url_for("them_tai_khoan")
                    )

            # =========================
            # MẬT KHẨU
            # =========================

            password_hash = generate_password_hash(
                password
            )

            try:
                # Lấy ID cửa hàng hiện tại
                store_id = g.cua_hang.id

                # TẠO ADMIN
                if role == "admin":
                    user = Admin(
                        cua_hang_id=store_id,
                        name=name,
                        username=username,
                        password=password_hash,
                        userRole=UserRole.ADMIN,
                        avatar=None,
                        email=email or None,
                        dienThoai=dien_thoai or None,
                        type="admin",
                        maAdmin=dao.generate_admin_code()
                    )

                # TẠO NHÂN VIÊN
                else:
                    user = NhanVien(
                        cua_hang_id=store_id,
                        name=name,
                        username=username,
                        password=password_hash,
                        userRole=UserRole.NHAN_VIEN,
                        avatar=None,
                        email=email or None,
                        dienThoai=dien_thoai or None,
                        type="nhanVien",
                        maNhanVien=dao.generate_employee_code(),
                        trangThai=True
                    )
                db.session.add(user)
                db.session.commit()

                flash(
                    "Thêm tài khoản thành công!",
                    "success"
                )

                return redirect(
                    url_for(
                        "account_management"
                    )
                )

            except Exception as e:
                db.session.rollback()
                print(
                    "Lỗi thêm tài khoản:",
                    e
                )

                flash(
                    "Không thể thêm tài khoản!",
                    "danger"
                )

                return redirect(
                    url_for("them_tai_khoan")
                )

        return render_template(
            "admin/them_tai_khoan.html"
        )

    @tenant_route(
        "/admin/tai-khoan/sua/<int:user_id>",
        methods=["GET", "POST"]
    )
    @login_required
    def sua_tai_khoan(user_id):

        if current_user.userRole != UserRole.ADMIN:
            flash(
                "Bạn không có quyền thực hiện chức năng này!",
                "danger"
            )

            return redirect(
                url_for("account_management")
            )

        user = dao.get_account_by_id(user_id, g.cua_hang.id)

        if not user:
            flash(
                "Không tìm thấy tài khoản!",
                "danger"
            )

            return redirect(
                url_for("account_management")
            )

        if request.method == "POST":

            name = request.form.get(
                "name",
                ""
            ).strip()

            username = request.form.get(
                "username",
                ""
            ).strip()

            email = request.form.get(
                "email",
                ""
            ).strip()

            dien_thoai = request.form.get(
                "dienThoai",
                ""
            ).strip()

            password = request.form.get(
                "password",
                ""
            )

            # =========================
            # KIỂM TRA
            # =========================

            if not name:
                flash(
                    "Vui lòng nhập họ tên!",
                    "danger"
                )

                return redirect(
                    url_for(
                        "sua_tai_khoan",
                        user_id=user_id
                    )
                )

            if not username:
                flash(
                    "Vui lòng nhập username!",
                    "danger"
                )

                return redirect(
                    url_for(
                        "sua_tai_khoan",
                        user_id=user_id
                    )
                )

            # =========================
            # KIỂM TRA USERNAME TRÙNG
            # =========================

            username_exists = User.query.filter(
                User.username == username,
                User.id != user_id
            ).first()

            if username_exists:
                flash(
                    "Username đã được sử dụng!",
                    "danger"
                )

                return redirect(
                    url_for(
                        "sua_tai_khoan",
                        user_id=user_id
                    )
                )

            # =========================
            # KIỂM TRA EMAIL
            # =========================

            if email:

                email_exists = User.query.filter(
                    User.email == email,
                    User.id != user_id
                ).first()

                if email_exists:
                    flash(
                        "Email đã được sử dụng!",
                        "danger"
                    )

                    return redirect(
                        url_for(
                            "sua_tai_khoan",
                            user_id=user_id
                        )
                    )

            # =========================
            # KIỂM TRA SĐT
            # =========================

            if dien_thoai:

                phone_exists = User.query.filter(
                    User.dienThoai == dien_thoai,
                    User.id != user_id
                ).first()

                if phone_exists:
                    flash(
                        "Số điện thoại đã được sử dụng!",
                        "danger"
                    )

                    return redirect(
                        url_for(
                            "sua_tai_khoan",
                            user_id=user_id
                        )
                    )

            try:

                user.name = name

                user.username = username

                user.email = (
                    email
                    if email
                    else None
                )

                user.dienThoai = (
                    dien_thoai
                    if dien_thoai
                    else None
                )

                # =========================
                # ĐỔI MẬT KHẨU
                # =========================

                if password:
                    user.password = (
                        generate_password_hash(
                            password
                        )
                    )

                if user.type == "nhanVien":
                    trang_thai = request.form.get(
                        "trangThai"
                    )

                    user.trangThai = (
                            trang_thai == "1"
                    )

                db.session.commit()

                flash(
                    "Cập nhật tài khoản thành công!",
                    "success"
                )

                return redirect(
                    url_for(
                        "account_management"
                    )
                )


            except Exception as e:

                db.session.rollback()

                print(
                    "Lỗi sửa tài khoản:",
                    e
                )

                flash(
                    "Không thể cập nhật tài khoản!",
                    "danger"
                )

        return render_template(
            "admin/sua_tai_khoan.html",
            user=user
        )

# TẠO ĐƠN HÀNG
    @tenant_route("/admin/gio-hang")
    @login_required
    def staff_cart():
        cart = session.get(
            "staff_cart",
            {}
        )

        total_quantity = sum(
            int(item["quantity"])
            for item in cart.values()
        )

        total_price = sum(
            float(item["price"])
            * int(item["quantity"])
            for item in cart.values()
        )

        return render_template(
            "admin/gio_hang_nhan_vien.html",

            cart=cart,

            total_quantity=total_quantity,

            total_price=total_price
        )

    @tenant_route("/admin/tao-don-hang")
    @login_required
    def create_staff_order():
        page = request.args.get("page", 1, type=int)
        cate_id = request.args.get('category_id')
        brand_id = request.args.get('brand_id')
        kw = request.args.get('kw')

        categories = dao.load_categories()
        brands = dao.load_brands()

        page_size = 8

        products = dao.load_products(
            kw=kw,
            cate_id=cate_id,
            brand_id=brand_id,
            page=page,
            page_size=page_size,
            active_only=True
        )

        total_products = dao.count_product(
            cate_id=cate_id,
            brand_id=brand_id,
            kw=kw,
            active_only=True
        )

        total_pages = math.ceil(total_products / page_size)

        staff_cart = session.get('staff_cart', {})

        total_quantity = sum(
            int(item['quantity'])
            for item in staff_cart.values()
        )

        return render_template(
            'admin/tao_don_hang.html',
            categories=categories,
            brands=brands,
            products=products,
            pages=total_pages,
            current_page=page,
            total_quantity=total_quantity
        )

    @tenant_route("/admin/chi-tiet-san-pham/<ma_san_pham>")
    @login_required
    def admin_product_detail(ma_san_pham):
        product = dao.get_product_by_id(ma_san_pham)

        if not product:
            flash("Không tìm thấy sản phẩm!", "danger")
            return redirect(url_for("create_staff_order"))

        if not product.trangThai:
            return "Sản phẩm này đã ngừng kinh doanh.", 404

        recommended_products = get_recommendations(
            ma_san_pham=product.maSanPham,
            user_id=current_user.id if current_user.is_authenticated else None,
            limit=4
        )

        # Ghi nhận hành vi XEM
        dao.add_behavior(current_user.id, product.maSanPham, "XEM")

        return render_template(
            "admin/product_detail_admin.html",
            product=product,
            recommended_products=recommended_products
        )

    @tenant_route("/api/admin/cart", methods=["POST"])
    @login_required
    def add_staff_cart():

        data = request.get_json(silent=True) or {}

        product_id = data.get("id")

        if product_id is None:
            return jsonify({
                "status": 400,
                "message": "Không xác định được sản phẩm!"
            }), 400

        # Tìm sản phẩm theo ID và cửa hàng hiện tại
        product = dao.get_product_by_id(
            product_id,
            g.cua_hang.id
        )

        if not product:
            return jsonify({
                "status": 404,
                "message": "Không tìm thấy sản phẩm!"
            }), 404

        if not product.trangThai:
            return jsonify({
                "status": 400,
                "message": "Sản phẩm này đã ngừng kinh doanh!"
            }), 400

        if product.soLuong <= 0:
            return jsonify({
                "status": 400,
                "message": "Sản phẩm đã hết hàng!"
            }), 400

        cart = session.get("staff_cart", {})
        product_id = str(product.id)

        if product_id in cart:

            if cart[product_id]["quantity"] >= product.soLuong:
                return jsonify({
                    "status": 400,
                    "message": "Số lượng sản phẩm trong đơn đã đạt tồn kho!"
                }), 400

            cart[product_id]["quantity"] += 1

        else:

            cart[product_id] = {
                "id": product.id,
                "name": product.tenSanPham,
                "price": float(product.giaBan),
                "image": product.hinhAnh,
                "category_id": product.danhMuc_id,
                "quantity": 1
            }

        session["staff_cart"] = cart
        session.modified = True

        total_quantity = sum(
            item["quantity"]
            for item in cart.values()
        )

        # Ghi nhận hành vi thêm vào giỏ hàng
        try:
            dao.add_behavior(
                current_user.id,
                product.id,
                "THEM_GIO_HANG",
                cua_hang_id=g.cua_hang.id
            )
        except Exception as e:
            print("Lỗi ghi nhận hành vi thêm giỏ hàng:", repr(e))

        return jsonify({
            "status": 200,
            "message": "Đã thêm sản phẩm vào đơn!",
            "total_quantity": total_quantity
        }), 200

    @tenant_route("/admin/api/cart/update", methods=["POST"])
    @login_required
    def update_staff_cart():

        data = request.get_json()

        product_id = str(data.get("id"))
        quantity = int(data.get("quantity", 1))

        staff_cart = session.get("staff_cart", {})

        if product_id not in staff_cart:
            return jsonify({
                "success": False,
                "message": "Sản phẩm không tồn tại trong giỏ hàng!"
            }), 404

        if quantity < 1:
            return jsonify({
                "success": False,
                "message": "Số lượng không hợp lệ!"
            }), 400

        staff_cart[product_id]["quantity"] = quantity

        session["staff_cart"] = staff_cart
        session.modified = True

        return jsonify({
            "success": True
        })

    @tenant_route("/admin/api/cart/delete", methods=["POST"])
    @login_required
    def delete_staff_cart():

        data = request.get_json()

        product_id = str(data.get("id"))

        staff_cart = session.get("staff_cart", {})

        if product_id in staff_cart:
            del staff_cart[product_id]

        session["staff_cart"] = staff_cart
        session.modified = True

        return jsonify({
            "success": True
        })

    @tenant_route("/api/admin/find-customer")
    @login_required
    def find_staff_customer():
        phone = request.args.get("phone")

        if not phone:
            return jsonify({

                "status": 400,

                "message":
                    "Vui lòng nhập số điện thoại!"

            })

        customer = dao.get_customer_by_phone(
            phone
        )

        if not customer:
            return jsonify({

                "status": 404,

                "message":
                    "Không tìm thấy khách hàng!"

            })

        session[
            "staff_customer_id"
        ] = customer.maKhachHang

        session.modified = True

        return jsonify({

            "status": 200,

            "customer": {

                "maKhachHang":
                    customer.maKhachHang,

                "name":
                    customer.name,

                "dienThoai":
                    customer.dienThoai

            }

        })

    from urllib.parse import quote

    @tenant_route("/admin/thanh-toan-qr")
    @login_required
    def staff_payment_qr():
        cart = session.get("staff_cart", {})

        if not cart:
            return redirect(url_for("create_staff_order"))

        total_price = sum(
            float(item["price"])
            * int(item["quantity"])
            for item in cart.values()
        )

        bank_id = app.config["BANK_ID"]
        bank_account = app.config["BANK_ACCOUNT"]
        bank_account_name = app.config["BANK_ACCOUNT_NAME"]

        noi_dung = "Thanh toan don hang NYCosmetics"

        qr_url = (
            f"https://img.vietqr.io/image/"
            f"{bank_id}-{bank_account}-compact2.png"
            f"?amount={int(total_price)}"
            f"&addInfo={quote(noi_dung)}"
            f"&accountName={quote(bank_account_name)}"
        )

        return render_template(
            "admin/qr_thanh_toan.html",
            total_price=total_price,
            qr_url=qr_url,
            noi_dung=noi_dung
        )

    @tenant_route("/admin/xuat-hoa-don")
    @login_required
    def export_staff_invoice():
        if current_user.userRole not in (UserRole.NHAN_VIEN, UserRole.ADMIN):
            flash(
                "Bạn không có quyền thực hiện chức năng này!",
                "danger"
            )
            return redirect(url_for("admin"))

        # Kiểm tra tài khoản có thuộc cửa hàng hiện tại không
        if current_user.cua_hang_id != g.cua_hang.id:
            flash("Tài khoản không thuộc cửa hàng hiện tại.", "danger")
            return redirect(url_for("..."))

        # Xác định nhân viên thực hiện đơn hàng
        if current_user.type == "nhanVien":
            if not current_user.trangThai:
                flash("Tài khoản nhân viên đã bị khóa.", "danger")
                return redirect(url_for("..."))

            nhan_vien_id = current_user.id

        elif current_user.type == "admin":
            nhan_vien_id = None

        else:
            flash("Bạn không có quyền thực hiện chức năng này.", "danger")
            return redirect(url_for("..."))

        # LẤY GIỎ HÀNG NHÂN VIÊN
        cart = session.get("staff_cart", {})

        if not cart:
            flash(
                "Giỏ hàng đang trống!",
                "warning"
            )
            return redirect(
                url_for("create_staff_order")
            )

        # LẤY KHÁCH HÀNG THEO SDT

        ma_khach_hang = session.get(
            "staff_customer_id"
        )

        if not ma_khach_hang:
            flash(
                "Vui lòng tìm và chọn khách hàng trước!",
                "warning"
            )

            return redirect(
                url_for("staff_cart")
            )

        # LẤY KHÁCH HÀNG
        customer = dao.get_customer_by_code(
            ma_khach_hang
        )

        if not customer:
            flash(
                "Không tìm thấy khách hàng!",
                "danger"
            )

            return redirect(
                url_for("staff_cart")
            )

        try:
            # TẠO MÃ ĐƠN HÀNG
            ma_don_hang = (dao.generate_order_code())

            # TÍNH TỔNG TIỀN
            tong_tien = 0
            for item in cart.values():
                tong_tien += (
                        float(item["price"])
                        *
                        int(item["quantity"])
                )

            # KIỂM TRA TỒN KHO
            for item in cart.values():
                product = dao.get_product_by_id(item["id"])

                if not product:
                    raise Exception(
                        f"Không tìm thấy sản phẩm "
                        f"{item['id']}!"
                    )

                if not product.trangThai:
                    raise Exception(
                        f"Sản phẩm '{product.tenSanPham}' đã ngừng kinh doanh!"
                    )

                so_luong = int(item["quantity"])

                if product.soLuong < so_luong:
                    raise Exception(
                        f"Sản phẩm "
                        f"{product.tenSanPham} "
                        f"không đủ tồn kho!"
                    )

            # THỜI GIAN TẠO HÓA ĐƠN
            ngay_tao_hoa_don = datetime.now()

            # TẠO ĐƠN HÀNG
            don_hang = DonHang(
                cua_hang_id=g.cua_hang.id,
                maDonHang=ma_don_hang,
                khach_hang_id=customer.id,
                nhan_vien_id=nhan_vien_id,
                ngayDat=ngay_tao_hoa_don,
                tongTien=tong_tien,
                trangThai="HoanThanh",
                diaChiGiao=customer.diaChi,
                phuongThucThanhToan="ThanhToanTaiCuaHang",
                trangThaiThanhToan="DaThanhToan"
            )

            db.session.add(don_hang)
            db.session.flush()

            # CHI TIẾT ĐƠN HÀNG
            for item in cart.values():
                product = dao.get_product_by_id(
                    item["id"],
                    g.cua_hang.id
                )

                if not product:
                    raise Exception(
                        f"Không tìm thấy sản phẩm {item['id']}!"
                    )

                so_luong = int(item["quantity"])
                don_gia = float(item["price"])
                thanh_tien = don_gia * so_luong

                chi_tiet = ChiTietDonHang(
                    cua_hang_id=g.cua_hang.id,
                    don_hang_id=don_hang.id,
                    san_pham_id=product.id,
                    soLuong=so_luong,
                    donGia=don_gia,
                    thanhTien=thanh_tien
                )

                db.session.add(chi_tiet)

            # TRỪ TỒN KHO
            for item in cart.values():
                product = dao.get_product_by_id(item["id"])
                so_luong = int(item["quantity"])
                product.soLuong -= so_luong

            # LƯU DATABASE
            db.session.commit()

            # XÓA SESSION
            session.pop("staff_cart", None)
            session.pop("staff_customer_id", None)
            session.modified = True

            # HIỂN THỊ HÓA ĐƠN
            return render_template(
                "admin/invoice.html",
                don_hang=don_hang,
                customer=customer,
                employee=current_user,
                cart=cart,
                total_price=tong_tien,
                ngay_tao_hoa_don=ngay_tao_hoa_don
            )
        except Exception as e:
            db.session.rollback()
            print("Lỗi xuất hóa đơn:", e)

            flash(
                "Không thể xuất hóa đơn!",
                "danger"
            )

            return redirect(url_for("staff_cart"))

    #   QL ĐƠN HÀNG
    @tenant_route("/admin/don-hang")
    @login_required
    def order_management():
        if current_user.userRole not in (
                UserRole.ADMIN,
                UserRole.NHAN_VIEN
        ):
            flash(
                "Bạn không có quyền truy cập!",
                "danger"
            )
            return redirect(
                url_for("admin")
            )

        page = request.args.get(
            "page",
            1,
            type=int
        )

        status = request.args.get(
            "status",
            "TatCa"
        )

        q = request.args.get(
            "q",
            ""
        ).strip()

        page_size = 5

        orders = dao.load_orders(
            status=status,
            page=page,
            page_size=page_size,
            q=q
        )

        for order in orders:
            order.allowed_statuses = (
                get_allowed_order_statuses(
                    order.trangThai
                )
            )

        total_orders = dao.count_orders(
            status=status,
            q=q
        )

        total_pages = math.ceil(
            total_orders / page_size
        )

        return render_template(
            "admin/quan_ly_don_hang.html",
            orders=orders,
            current_page=page,
            total_pages=total_pages,
            total_orders=total_orders,
            current_status=status,
            q=q
        )

    @tenant_route("/api/admin/pending-orders")
    @login_required
    def pending_orders():
        count = dao.count_pending_orders()

        return {
            "count": count
        }

    @tenant_route("/admin/don-hang/<ma_don_hang>/cap-nhat", methods=["POST"])
    @login_required
    def update_order_status(ma_don_hang):
        if current_user.userRole not in (
            UserRole.NHAN_VIEN,
            UserRole.ADMIN
        ):
            flash(
                "Bạn không có quyền thực hiện chức năng này!",
                "danger"
            )
            return redirect(
                url_for("order_management")
            )

        don_hang = DonHang.query.filter(
            DonHang.maDonHang == ma_don_hang
        ).first()

        if not don_hang:
            flash(
                "Không tìm thấy đơn hàng!",
                "danger"
            )
            return redirect(
                url_for("order_management")
            )

        trang_thai_moi = request.form.get(
            "trangThai"
        )

        thanh_toan_moi = request.form.get(
            "trangThaiThanhToan"
        )

        if trang_thai_moi == "DaGiao":
            thanh_toan_moi = "DaThanhToan"

        # =====================================
        # TRẠNG THÁI HIỆN TẠI
        # =====================================

        trang_thai_cu = don_hang.trangThai

        # =====================================
        # QUY TẮC CHUYỂN TRẠNG THÁI
        # =====================================

        quy_tac_trang_thai = {

            "ChoXacNhan": [
                "ChoXacNhan",
                "DaXacNhan",
                "DaHuy"
            ],

            "DaXacNhan": [
                "DaXacNhan",
                "DangGiao",
                "DaHuy"
            ],

            "DangGiao": [
                "DangGiao",
                "DaGiao"
            ],

            "DaGiao": [
                "DaGiao"
            ],

            "DaHuy": [
                "DaHuy"
            ]
        }

        trang_thai_duoc_phep = quy_tac_trang_thai.get(trang_thai_cu, [])

        if trang_thai_moi not in trang_thai_duoc_phep:

            flash(
                "Không thể chuyển trạng thái "
                "đơn hàng theo quy trình!",
                "danger"
            )

            return redirect(
                url_for("order_management")
            )

        # =====================================
        # KIỂM TRA THANH TOÁN
        # =====================================

        if thanh_toan_moi not in [
            "ChuaThanhToan",
            "DaThanhToan"
        ]:

            flash(
                "Trạng thái thanh toán không hợp lệ!",
                "danger"
            )

            return redirect(
                url_for("order_management")
            )

        # Đã giao / đã hủy thì không sửa thanh toán
        if (
            trang_thai_cu in [
                # "DaGiao",
                "DaHuy"
            ]
            and thanh_toan_moi
            != don_hang.trangThaiThanhToan
        ):

            flash(
                "Không thể thay đổi trạng thái thanh toán của đơn hàng này!",
                "danger"
            )

            return redirect(
                url_for("order_management")
            )

        try:

            # =====================================
            # HỦY ĐƠN → HOÀN TỒN KHO
            # =====================================

            if (
                trang_thai_moi == "DaHuy"
                and trang_thai_cu != "DaHuy"
            ):

                restore_order_stock(don_hang)

            # =====================================
            # CẬP NHẬT TRẠNG THÁI
            # =====================================

            don_hang.trangThai = trang_thai_moi

            # =====================================
            # CẬP NHẬT THANH TOÁN
            # =====================================

            don_hang.trangThaiThanhToan = (
                thanh_toan_moi
            )

            if thanh_toan_moi == "DaThanhToan":

                if not don_hang.ngayThanhToan:
                    don_hang.ngayThanhToan = (
                        datetime.now()
                    )

            else:

                don_hang.ngayThanhToan = None

            db.session.commit()

            flash(
                "Cập nhật đơn hàng thành công!",
                "success"
            )

        except Exception as e:

            db.session.rollback()

            print(
                "Lỗi cập nhật đơn hàng:",
                e
            )

            flash(
                "Không thể cập nhật đơn hàng!",
                "danger"
            )

        return redirect(
            url_for("order_management")
        )
    # Xem chi tiết DH
    @tenant_route("/admin/don-hang/<ma_don_hang>", methods=["GET"])
    @login_required
    def admin_order_detail(ma_don_hang):
        if current_user.userRole not in (
                UserRole.NHAN_VIEN,
                UserRole.ADMIN
        ):
            flash(
                "Bạn không có quyền xem đơn hàng!",
                "danger"
            )
            return redirect(
                url_for("order_management")
            )

        don_hang = DonHang.query.filter(
            DonHang.maDonHang == ma_don_hang
        ).first()

        if not don_hang:
            flash(
                "Không tìm thấy đơn hàng!",
                "danger"
            )
            return redirect(
                url_for("order_management")
            )

        don_hang = DonHang.query.filter_by(
            maDonHang=ma_don_hang,
            cua_hang_id=g.cua_hang.id
        ).first_or_404()

        chi_tiet = ChiTietDonHang.query.filter_by(
            don_hang_id=don_hang.id,
            cua_hang_id=g.cua_hang.id
        ).all()

        return render_template(
            "admin/chi_tiet_don_hang.html",
            don_hang=don_hang,
            chi_tiet=chi_tiet
        )

# QUẢN LÝ SẢN PHẨM
    @tenant_route("/admin/san-pham")
    @login_required
    def product_management():
        if current_user.userRole not in (
            UserRole.ADMIN,
            UserRole.NHAN_VIEN
        ):
            flash(
                "Bạn không có quyền truy cập!",
                "danger"
            )
            return redirect(url_for("admin"))

        page = request.args.get(
            "page",
            1,
            type=int
        )

        cate_id = request.args.get(
            "category_id"
        )

        brand_id = request.args.get(
            "brand_id"
        )

        kw = request.args.get("kw", "").strip()

        stock_status = request.args.get("stock_status", "TatCa")

        if stock_status not in ["TatCa", "DuoiTonToiThieu"]:
            stock_status = "TatCa"

        categories = dao.load_categories()
        brands = dao.load_brands()

        products = dao.load_products(
            kw=kw,
            cate_id=cate_id,
            brand_id=brand_id,
            page=page,
            page_size=8,
            stock_status=stock_status
        )

        total_products = dao.count_product(
            cate_id=cate_id,
            brand_id=brand_id,
            kw=kw,
            stock_status=stock_status
        )

        page_size = 8

        total_pages = math.ceil(
            total_products / page_size
        )

        return render_template(
            "admin/quan_ly_san_pham.html",
            products=products,
            categories=categories,
            brands=brands,
            total_pages=total_pages,
            total_products=total_products,
            current_page=page,
            current_category=cate_id,
            current_brand=brand_id,
            kw=kw,
            stock_status=stock_status
        )

    @app.context_processor
    def low_stock_product():

        low_stock_count = SanPham.query.filter(
            SanPham.soLuong <= SanPham.tonToiThieu
        ).count()

        return {"low_stock_count": low_stock_count}

    @tenant_route("/admin/san-pham/them", methods=["GET", "POST"])
    @login_required
    def add_product():

        # KIỂM TRA QUYỀN
        if current_user.userRole not in (
                UserRole.ADMIN,
                UserRole.NHAN_VIEN
        ):
            flash(
                "Bạn không có quyền thực hiện chức năng này!",
                "danger"
            )
            return redirect(url_for("product_management"))

        # LẤY DANH MỤC VÀ THƯƠNG HIỆU
        categories = dao.load_categories(g.cua_hang.id)
        brands = dao.load_brands(g.cua_hang.id)

        if request.method == "POST":

            # LẤY DỮ LIỆU FORM
            ten_san_pham = request.form.get(
                "tenSanPham", ""
            ).strip()

            ma_danh_muc = request.form.get("maDanhMuc")
            ma_thuong_hieu = request.form.get("maThuongHieu")

            gia_ban = request.form.get("giaBan")
            gia_nhap = request.form.get("giaNhap")

            so_luong = request.form.get("soLuong", 0)
            ton_toi_thieu = request.form.get("tonToiThieu", 0)

            mo_ta = request.form.get("moTa")
            thanh_phan = request.form.get("thanhPhan")
            cong_dung = request.form.get("congDung")

            image_file = request.files.get("hinhAnh")

            try:
                # KIỂM TRA THÔNG TIN BẮT BUỘC
                if not ten_san_pham:
                    raise ValueError("Vui lòng nhập tên sản phẩm!")

                if not ma_danh_muc:
                    raise ValueError("Vui lòng chọn danh mục!")

                if not ma_thuong_hieu:
                    raise ValueError("Vui lòng chọn thương hiệu!")

                if gia_ban is None or gia_ban.strip() == "":
                    raise ValueError("Vui lòng nhập giá bán!")

                if gia_nhap is None or gia_nhap.strip() == "":
                    raise ValueError("Vui lòng nhập giá nhập!")

                # CHUYỂN ĐỔI VÀ KIỂM TRA SỐ LIỆU
                gia_ban = float(gia_ban)
                gia_nhap = float(gia_nhap)
                so_luong = int(so_luong)
                ton_toi_thieu = int(ton_toi_thieu)

                if gia_ban < 0 or gia_nhap < 0:
                    raise ValueError("Giá sản phẩm không được âm!")

                if so_luong < 0 or ton_toi_thieu < 0:
                    raise ValueError("Số lượng không được âm!")

                # TÌM DANH MỤC THEO MÃ DM HOẶC ID
                danh_muc = dao.get_category_by_id(
                    ma_danh_muc,
                    g.cua_hang.id
                )

                if not danh_muc:
                    raise ValueError("Không tìm thấy danh mục đã chọn!")

                # TÌM THƯƠNG HIỆU THEO MÃ TH HOẶC ID
                thuong_hieu = dao.get_brand_by_id(
                    ma_thuong_hieu,
                    g.cua_hang.id
                )

                if not thuong_hieu:
                    raise ValueError("Không tìm thấy thương hiệu đã chọn!")

                # SINH MÃ SẢN PHẨM
                ma_san_pham = dao.generate_product_code()

                # UPLOAD ẢNH LÊN CLOUDINARY
                image_url = None

                if image_file and image_file.filename:
                    image_url = upload_product_image(
                        image_file,
                        ma_san_pham
                    )

                # TẠO SẢN PHẨM
                product = SanPham(
                    cua_hang_id=g.cua_hang.id,
                    maSanPham=ma_san_pham,
                    tenSanPham=ten_san_pham,

                    # LƯU ID KHÓA NGOẠI, KHÔNG LƯU MÃ NGHIỆP VỤ
                    danhMuc_id=danh_muc.id,
                    thuongHieu_id=thuong_hieu.id,

                    giaBan=gia_ban,
                    giaNhap=gia_nhap,
                    soLuong=so_luong,
                    tonToiThieu=ton_toi_thieu,

                    hinhAnh=image_url,
                    moTa=mo_ta,
                    thanhPhan=thanh_phan,
                    congDung=cong_dung,
                    trangThai=True
                )

                # LƯU DATABASE
                db.session.add(product)
                db.session.commit()

                flash(
                    "Thêm sản phẩm thành công!",
                    "success"
                )

                return redirect(url_for("product_management"))

            except ValueError as e:
                db.session.rollback()

                flash(str(e), "danger")

            except Exception as e:
                db.session.rollback()

                print("Lỗi thêm sản phẩm:", e)

                flash(
                    "Không thể thêm sản phẩm. Vui lòng kiểm tra lại dữ liệu!",
                    "danger"
                )

        return render_template(
            "admin/them_san_pham.html",
            categories=categories,
            brands=brands
        )

    @tenant_route(
        "/admin/san-pham/sua/<ma_san_pham>",
        methods=["GET", "POST"]
    )
    @login_required
    def edit_product(ma_san_pham):

        # KIỂM TRA QUYỀN
        if current_user.userRole not in (
                UserRole.ADMIN,
                UserRole.NHAN_VIEN
        ):
            flash(
                "Bạn không có quyền thực hiện chức năng này!",
                "danger"
            )
            return redirect(url_for("product_management"))

        store_id = g.cua_hang.id

        # LẤY SẢN PHẨM THEO MÃ HOẶC ID, GIỚI HẠN THEO CỬA HÀNG
        product = dao.get_product_by_id(
            ma_san_pham,
            store_id
        )

        if not product:
            flash(
                "Không tìm thấy sản phẩm!",
                "danger"
            )
            return redirect(url_for("product_management"))

        # LẤY DANH MỤC VÀ THƯƠNG HIỆU
        categories = dao.load_categories()
        brands = dao.load_brands()

        if request.method == "POST":

            try:
                # LẤY DỮ LIỆU FORM
                ten_san_pham = request.form.get(
                    "tenSanPham", ""
                ).strip()

                ma_danh_muc = request.form.get("maDanhMuc")
                ma_thuong_hieu = request.form.get("maThuongHieu")

                gia_ban = request.form.get("giaBan")
                gia_nhap = request.form.get("giaNhap")

                so_luong = request.form.get("soLuong")
                ton_toi_thieu = request.form.get("tonToiThieu")

                mo_ta = request.form.get("moTa")
                thanh_phan = request.form.get("thanhPhan")
                cong_dung = request.form.get("congDung")

                trang_thai = request.form.get("trangThai")

                # KIỂM TRA THÔNG TIN BẮT BUỘC
                if not ten_san_pham:
                    raise ValueError("Vui lòng nhập tên sản phẩm!")

                if not ma_danh_muc:
                    raise ValueError("Vui lòng chọn danh mục!")

                if not ma_thuong_hieu:
                    raise ValueError("Vui lòng chọn thương hiệu!")

                if not gia_ban or not gia_nhap:
                    raise ValueError("Vui lòng nhập giá bán và giá nhập!")

                if so_luong is None or ton_toi_thieu is None:
                    raise ValueError("Vui lòng nhập số lượng và tồn tối thiểu!")

                # CHUYỂN ĐỔI KIỂU DỮ LIỆU
                gia_ban = float(gia_ban)
                gia_nhap = float(gia_nhap)
                so_luong = int(so_luong)
                ton_toi_thieu = int(ton_toi_thieu)

                if gia_ban < 0 or gia_nhap < 0:
                    raise ValueError("Giá sản phẩm không được âm!")

                if so_luong < 0 or ton_toi_thieu < 0:
                    raise ValueError("Số lượng không được âm!")

                # TÌM DANH MỤC THEO MÃ HOẶC ID
                danh_muc = dao.get_category_by_id(
                    ma_danh_muc,
                    store_id
                )

                if not danh_muc:
                    raise ValueError("Không tìm thấy danh mục đã chọn!")

                # TÌM THƯƠNG HIỆU THEO MÃ HOẶC ID
                thuong_hieu = dao.get_brand_by_id(
                    ma_thuong_hieu,
                    store_id
                )

                if not thuong_hieu:
                    raise ValueError("Không tìm thấy thương hiệu đã chọn!")

                # CẬP NHẬT THÔNG TIN SẢN PHẨM
                product.tenSanPham = ten_san_pham
                product.danhMuc_id = danh_muc.id
                product.thuongHieu_id = thuong_hieu.id
                product.giaBan = gia_ban
                product.giaNhap = gia_nhap
                product.soLuong = so_luong
                product.tonToiThieu = ton_toi_thieu
                product.moTa = mo_ta
                product.thanhPhan = thanh_phan
                product.congDung = cong_dung
                product.trangThai = (trang_thai == "1")
                image_file = request.files.get("hinhAnh")

                if image_file and image_file.filename:
                    image_url = upload_product_image(
                        image_file,
                        product.maSanPham
                    )

                    product.hinhAnh = image_url

                # LƯU DATABASE
                db.session.commit()

                flash(
                    "Cập nhật sản phẩm thành công!",
                    "success"
                )

                return redirect(url_for("product_management"))

            except ValueError as e:
                db.session.rollback()

                flash(str(e), "danger")

            except Exception as e:
                db.session.rollback()

                print("Lỗi cập nhật sản phẩm:", e)

                flash(
                    "Không thể cập nhật sản phẩm. Vui lòng kiểm tra lại dữ liệu!",
                    "danger"
                )

        return render_template(
            "admin/sua_san_pham.html",
            product=product,
            categories=categories,
            brands=brands
        )

    @tenant_route(
        "/admin/san-pham/xoa/<ma_san_pham>",
        methods=["POST"]
    )
    @login_required
    def delete_product(ma_san_pham):

        if current_user.userRole not in (
                UserRole.ADMIN,
                UserRole.NHAN_VIEN
        ):
            flash(
                "Bạn không có quyền thực hiện chức năng này!",
                "danger"
            )
            return redirect(
                url_for("product_management")
            )

        product = dao.get_product_by_id(
            ma_san_pham,
            g.cua_hang.id
        )

        if not product:
            flash(
                "Không tìm thấy sản phẩm!",
                "danger"
            )
            return redirect(
                url_for("product_management")
            )

        try:
            product.trangThai = False

            db.session.commit()

            flash(
                "Đã ngừng bán sản phẩm!",
                "success"
            )

        except Exception as e:
            db.session.rollback()

            print(
                "Lỗi xóa sản phẩm:",
                e
            )

            flash(
                "Không thể xóa sản phẩm!",
                "danger"
            )

        return redirect(
            url_for("product_management")
        )

# QUẢN LÝ DANH MỤC
    @tenant_route("/admin/danh-muc")
    @login_required
    def category_management():

        # KIỂM TRA QUYỀN
        if current_user.userRole != UserRole.ADMIN:
            flash(
                "Bạn không có quyền truy cập chức năng này!",
                "danger"
            )
            return redirect(url_for("admin"))

        store_id = g.cua_hang.id

        # LẤY TỪ KHÓA TÌM KIẾM
        kw = request.args.get("kw", "").strip()

        # LẤY TRANG HIỆN TẠI
        current_page = request.args.get(
            "page", 1, type=int
        )

        # SỐ DANH MỤC MỖI TRANG
        per_page = 8

        # TRUY VẤN DANH MỤC THEO CỬA HÀNG
        query = DanhMuc.query.filter_by(
            cua_hang_id=store_id
        )

        # TÌM KIẾM THEO MÃ HOẶC TÊN DANH MỤC
        if kw:
            search = f"%{kw}%"

            query = query.filter(
                (DanhMuc.maDanhMuc.ilike(search)) |
                (DanhMuc.tenDanhMuc.ilike(search))
            )

        # TỔNG SỐ DANH MỤC
        total_categories = query.count()

        # TỔNG SỐ TRANG
        total_pages = (
                (total_categories + per_page - 1) // per_page
        )

        # ĐẢM BẢO TRANG HỢP LỆ
        if total_pages > 0:
            current_page = max(
                1, min(current_page, total_pages)
            )
        else:
            current_page = 1

        # LẤY DANH SÁCH DANH MỤC THEO TRANG
        categories = query.order_by(
            DanhMuc.id.desc()
        ).offset(
            (current_page - 1) * per_page
        ).limit(
            per_page
        ).all()

        return render_template(
            "admin/quan_ly_danh_muc.html",
            categories=categories,
            kw=kw,
            total_categories=total_categories,
            current_page=current_page,
            total_pages=total_pages
        )

    # THÊM DANH MỤC
    @tenant_route("/admin/danh-muc/them", methods=["GET", "POST"])
    @login_required
    def add_category():

        if current_user.userRole != UserRole.ADMIN:
            flash("Bạn không có quyền thực hiện chức năng này!", "danger")
            return redirect(url_for("category_management"))

        store_id = g.cua_hang.id

        if request.method == "POST":

            ten_danh_muc = request.form.get(
                "tenDanhMuc", ""
            ).strip()

            mo_ta = request.form.get("moTa", "").strip()

            try:
                if not ten_danh_muc:
                    raise ValueError("Vui lòng nhập tên danh mục!")

                # Kiểm tra tên danh mục trùng trong cùng cửa hàng
                existed = DanhMuc.query.filter(
                    DanhMuc.cua_hang_id == store_id,
                    db.func.lower(DanhMuc.tenDanhMuc) == ten_danh_muc.lower()
                ).first()

                if existed:
                    raise ValueError("Tên danh mục đã tồn tại!")

                dao.create_category(
                    tenDanhMuc=ten_danh_muc,
                    cua_hang_id=store_id,
                    moTa=mo_ta or None
                )

                flash("Thêm danh mục thành công!", "success")
                return redirect(url_for("category_management"))

            except ValueError as e:
                db.session.rollback()
                flash(str(e), "danger")

            except Exception as e:
                db.session.rollback()
                print("Lỗi thêm danh mục:", e)
                flash("Không thể thêm danh mục!", "danger")

        return render_template("admin/them_danh_muc.html")

    # SỬA DANH MỤC
    @tenant_route(
        "/admin/danh-muc/sua/<int:category_id>",
        methods=["GET", "POST"]
    )
    @login_required
    def edit_category(category_id):

        if current_user.userRole != UserRole.ADMIN:
            flash("Bạn không có quyền thực hiện chức năng này!", "danger")
            return redirect(url_for("category_management"))

        store_id = g.cua_hang.id

        category = DanhMuc.query.filter_by(
            id=category_id,
            cua_hang_id=store_id
        ).first()

        if not category:
            flash("Không tìm thấy danh mục!", "danger")
            return redirect(url_for("category_management"))

        if request.method == "POST":

            ten_danh_muc = request.form.get(
                "tenDanhMuc", ""
            ).strip()

            mo_ta = request.form.get("moTa", "").strip()

            try:
                if not ten_danh_muc:
                    raise ValueError("Vui lòng nhập tên danh mục!")

                # Kiểm tra trùng tên, loại trừ danh mục hiện tại
                existed = DanhMuc.query.filter(
                    DanhMuc.cua_hang_id == store_id,
                    DanhMuc.id != category_id,
                    db.func.lower(DanhMuc.tenDanhMuc) == ten_danh_muc.lower()
                ).first()

                if existed:
                    raise ValueError("Tên danh mục đã được sử dụng!")

                category.tenDanhMuc = ten_danh_muc
                category.moTa = mo_ta or None

                db.session.commit()

                flash("Cập nhật danh mục thành công!", "success")
                return redirect(url_for("category_management"))

            except ValueError as e:
                db.session.rollback()
                flash(str(e), "danger")

            except Exception as e:
                db.session.rollback()
                print("Lỗi sửa danh mục:", e)
                flash("Không thể cập nhật danh mục!", "danger")

        return render_template(
            "admin/sua_danh_muc.html",
            category=category
        )

    # ẨN DANH MỤC
    @tenant_route(
        "/admin/danh-muc/xoa/<int:category_id>",
        methods=["POST"]
    )
    @login_required
    def delete_category(category_id):

        if current_user.userRole != UserRole.ADMIN:
            flash("Bạn không có quyền thực hiện chức năng này!", "danger")
            return redirect(url_for("category_management"))

        category = DanhMuc.query.filter_by(
            id=category_id,
            cua_hang_id=g.cua_hang.id
        ).first()

        if not category:
            flash("Không tìm thấy danh mục!", "danger")
            return redirect(url_for("category_management"))

        try:
            category.trangThai = False

            db.session.commit()

            flash("Đã ẩn danh mục thành công!", "success")

        except Exception as e:
            db.session.rollback()
            print("Lỗi ẩn danh mục:", e)
            flash("Không thể ẩn danh mục!", "danger")

        return redirect(url_for("category_management"))

# QUẢN LÝ THƯƠNG HIỆU
    @tenant_route("/admin/thuong-hieu")
    @login_required
    def brand_management():

        # KIỂM TRA QUYỀN
        if current_user.userRole != UserRole.ADMIN:
            flash(
                "Bạn không có quyền truy cập chức năng này!",
                "danger"
            )
            return redirect(url_for("admin"))

        store_id = g.cua_hang.id

        # LẤY TỪ KHÓA TÌM KIẾM
        kw = request.args.get("kw", "").strip()

        # LẤY TRANG HIỆN TẠI
        current_page = request.args.get(
            "page", 1, type=int
        )

        # SỐ THƯƠNG HIỆU MỖI TRANG
        per_page = 8

        # TRUY VẤN THƯƠNG HIỆU THEO CỬA HÀNG
        query = ThuongHieu.query.filter_by(
            cua_hang_id=store_id
        )

        # TÌM KIẾM THEO MÃ, TÊN
        if kw:
            search = f"%{kw}%"

            query = query.filter(
                (ThuongHieu.maThuongHieu.ilike(search)) |
                (ThuongHieu.tenThuongHieu.ilike(search))
            )

        # TỔNG SỐ THƯƠNG HIỆU
        total_brands = query.count()

        # TỔNG SỐ TRANG
        total_pages = (
                (total_brands + per_page - 1) // per_page
        )

        # ĐẢM BẢO TRANG HỢP LỆ
        if total_pages > 0:
            current_page = max(
                1, min(current_page, total_pages)
            )
        else:
            current_page = 1

        # LẤY DANH SÁCH THƯƠNG HIỆU THEO TRANG
        brands = query.order_by(
            ThuongHieu.id.desc()
        ).offset(
            (current_page - 1) * per_page
        ).limit(
            per_page
        ).all()

        return render_template(
            "admin/quan_ly_thuong_hieu.html",
            brands=brands,
            kw=kw,
            total_brands=total_brands,
            current_page=current_page,
            total_pages=total_pages
        )

    # THÊM THƯƠNG HIỆU
    @tenant_route(
        "/admin/thuong-hieu/them",
        methods=["GET", "POST"]
    )
    @login_required
    def add_brand():

        # KIỂM TRA QUYỀN
        if current_user.userRole != UserRole.ADMIN:
            flash(
                "Bạn không có quyền thực hiện chức năng này!",
                "danger"
            )
            return redirect(url_for("brand_management"))

        if request.method == "POST":

            # LẤY DỮ LIỆU FORM
            ten_thuong_hieu = request.form.get(
                "tenThuongHieu", ""
            ).strip()

            quoc_gia = request.form.get(
                "quocGia", ""
            ).strip()

            mo_ta = request.form.get(
                "moTa", ""
            ).strip()

            logo_file = request.files.get("logo_file")

            try:
                # KIỂM TRA THÔNG TIN BẮT BUỘC
                if not ten_thuong_hieu:
                    raise ValueError(
                        "Vui lòng nhập tên thương hiệu!"
                    )

                # KIỂM TRA TRÙNG TÊN THƯƠNG HIỆU
                existed = ThuongHieu.query.filter(
                    ThuongHieu.cua_hang_id == g.cua_hang.id,
                    db.func.lower(ThuongHieu.tenThuongHieu)
                    == ten_thuong_hieu.lower()
                ).first()

                if existed:
                    raise ValueError(
                        "Tên thương hiệu đã tồn tại!"
                    )

                # SINH MÃ THƯƠNG HIỆU
                ma_thuong_hieu = dao.generate_brand_code(
                    g.cua_hang.id
                )

                # UPLOAD LOGO LÊN CLOUDINARY
                logo_url = None

                if logo_file and logo_file.filename:
                    result = cloudinary.uploader.upload(
                        logo_file,
                        folder="nycosmetics/brands",
                        public_id=ma_thuong_hieu,
                        overwrite=True,
                        resource_type="image"
                    )

                    logo_url = result.get("secure_url")

                # TẠO THƯƠNG HIỆU
                brand = ThuongHieu(
                    cua_hang_id=g.cua_hang.id,
                    maThuongHieu=ma_thuong_hieu,
                    tenThuongHieu=ten_thuong_hieu,
                    quocGia=quoc_gia or None,
                    logo=logo_url,
                    moTa=mo_ta or None,
                    trangThai=True
                )

                # LƯU DATABASE
                db.session.add(brand)
                db.session.commit()

                flash(
                    "Thêm thương hiệu thành công!",
                    "success"
                )

                return redirect(
                    url_for("brand_management")
                )

            except ValueError as e:
                db.session.rollback()
                flash(str(e), "danger")

            except Exception as e:
                db.session.rollback()
                print("Lỗi thêm thương hiệu:", e)

                flash(
                    "Không thể thêm thương hiệu. "
                    "Vui lòng kiểm tra lại dữ liệu!",
                    "danger"
                )

        return render_template(
            "admin/them_thuong_hieu.html"
        )

    # SỬA THƯƠNG HIỆU
    @tenant_route(
        "/admin/thuong-hieu/sua/<int:brand_id>",
        methods=["GET", "POST"]
    )
    @login_required
    def edit_brand(brand_id):

        # KIỂM TRA QUYỀN
        if current_user.userRole != UserRole.ADMIN:
            flash(
                "Bạn không có quyền thực hiện chức năng này!",
                "danger"
            )
            return redirect(url_for("brand_management"))

        # TÌM THƯƠNG HIỆU THEO ID VÀ CỬA HÀNG
        brand = ThuongHieu.query.filter_by(
            id=brand_id,
            cua_hang_id=g.cua_hang.id
        ).first()

        if not brand:
            flash(
                "Không tìm thấy thương hiệu!",
                "danger"
            )
            return redirect(url_for("brand_management"))

        if request.method == "POST":

            # LẤY DỮ LIỆU FORM
            ten_thuong_hieu = request.form.get(
                "tenThuongHieu", ""
            ).strip()

            quoc_gia = request.form.get(
                "quocGia", ""
            ).strip()

            mo_ta = request.form.get(
                "moTa", ""
            ).strip()

            logo_file = request.files.get("logo_file")

            try:
                # KIỂM TRA THÔNG TIN BẮT BUỘC
                if not ten_thuong_hieu:
                    raise ValueError(
                        "Vui lòng nhập tên thương hiệu!"
                    )

                # KIỂM TRA TRÙNG TÊN THƯƠNG HIỆU
                existed = ThuongHieu.query.filter(
                    ThuongHieu.cua_hang_id == g.cua_hang.id,
                    ThuongHieu.id != brand_id,
                    db.func.lower(ThuongHieu.tenThuongHieu)
                    == ten_thuong_hieu.lower()
                ).first()

                if existed:
                    raise ValueError(
                        "Tên thương hiệu đã được sử dụng!"
                    )

                # CẬP NHẬT THÔNG TIN THƯƠNG HIỆU
                brand.tenThuongHieu = ten_thuong_hieu
                brand.quocGia = quoc_gia or None
                brand.moTa = mo_ta or None

                # UPLOAD LOGO LÊN CLOUDINARY
                if logo_file and logo_file.filename:
                    result = cloudinary.uploader.upload(
                        logo_file,
                        folder="nycosmetics/brands",
                        public_id=brand.maThuongHieu,
                        overwrite=True,
                        resource_type="image"
                    )

                    brand.logo = result.get("secure_url")

                # LƯU DATABASE
                db.session.commit()

                flash(
                    "Cập nhật thương hiệu thành công!",
                    "success"
                )

                return redirect(
                    url_for("brand_management")
                )

            except ValueError as e:
                db.session.rollback()
                flash(str(e), "danger")

            except Exception as e:
                db.session.rollback()

                print("Lỗi sửa thương hiệu:", e)

                flash(
                    "Không thể cập nhật thương hiệu. "
                    "Vui lòng kiểm tra lại dữ liệu!",
                    "danger"
                )

        return render_template(
            "admin/sua_thuong_hieu.html",
            brand=brand
        )

    # ẨN THƯƠNG HIỆU
    @tenant_route(
        "/admin/thuong-hieu/xoa/<int:brand_id>",
        methods=["POST"]
    )

    @login_required
    def delete_brand(brand_id):

        if current_user.userRole != UserRole.ADMIN:
            flash("Bạn không có quyền thực hiện chức năng này!", "danger")
            return redirect(url_for("brand_management"))

        brand = ThuongHieu.query.filter_by(
            id=brand_id,
            cua_hang_id=g.cua_hang.id
        ).first()

        if not brand:
            flash("Không tìm thấy thương hiệu!", "danger")
            return redirect(url_for("brand_management"))

        try:
            brand.trangThai = False

            db.session.commit()

            flash("Đã ẩn thương hiệu thành công!", "success")

        except Exception as e:
            db.session.rollback()
            print("Lỗi ẩn thương hiệu:", e)
            flash("Không thể ẩn thương hiệu!", "danger")

        return redirect(url_for("brand_management"))

@login.user_loader
def get_user(user_id):
    return dao.get_user_by_userid(int(user_id))

register_routes(app)

from nycosmetics.saas import public_bp, nysaas_bp, platform_admin_bp
app.register_blueprint(public_bp)
app.register_blueprint(nysaas_bp)
app.register_blueprint(platform_admin_bp)
if __name__ == "__main__":
    app.run(debug=True)
