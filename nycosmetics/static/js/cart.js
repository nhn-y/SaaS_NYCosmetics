
// Lấy URL gốc của cửa hàng theo slug, ví dụ: /nycosmetics
function storeUrl(path) {
    const basePath = (window.STORE_BASE_PATH || "").replace(/\/+$/, "");
    const cleanPath = path.startsWith("/") ? path : `/${path}`;
    return `${basePath}${cleanPath}`;
}

// Đọc JSON an toàn và xử lý cả lỗi HTTP lẫn lỗi nghiệp vụ
async function readApiResponse(response, defaultMessage) {
    let data;

    try {
        data = await response.json();
    } catch (error) {
        throw new Error("Máy chủ trả về dữ liệu không hợp lệ.");
    }

    if (!response.ok) {
        if (response.status === 401) {
            alert(data.message || "Vui lòng đăng nhập để tiếp tục.");
            window.location.href = storeUrl("/login");
            throw new Error("Bạn chưa đăng nhập.");
        }

        throw new Error(data.message || defaultMessage);
    }

    // API thêm giỏ hàng dùng status; API cập nhật/xóa dùng success
    if (data.success === false || (data.status && data.status !== 200)) {
        throw new Error(data.message || defaultMessage);
    }

    return data;
}

// Cập nhật badge số lượng giỏ hàng
function updateCartCounters(totalQuantity) {
    document.querySelectorAll(".cart-counter").forEach(element => {
        element.textContent = Number(totalQuantity || 0);
    });
}

// Cập nhật tổng tiền ở các vị trí trên trang
function updateCartPrices(totalPrice) {
    const formattedPrice =
        `${Number(totalPrice || 0).toLocaleString("vi-VN")} VNĐ`;

    document.querySelectorAll(".cart-price, .cart-new-price").forEach(element => {
        element.textContent = formattedPrice;
    });
}

// THÊM SẢN PHẨM VÀO GIỎ
// Backend chỉ cần mã sản phẩm và tự lấy thông tin từ database.
async function addToCart(maSanPham) {
    if (maSanPham === null || maSanPham === undefined || maSanPham === "") {
        alert("Không xác định được sản phẩm cần thêm!");
        return;
    }

    try {
        const response = await fetch(storeUrl("/api/cart"), {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "Accept": "application/json"
            },
            credentials: "same-origin",
            body: JSON.stringify({
                maSanPham: String(maSanPham)
            })
        });

        const data = await readApiResponse(
            response,
            "Không thể thêm sản phẩm vào giỏ hàng!"
        );

        updateCartCounters(data.total_quantity);

        if (data.total_price !== undefined) {
            updateCartPrices(data.total_price);
        }

        alert(data.message || "Đã thêm sản phẩm vào giỏ hàng!");
    } catch (error) {
        // Không hiển thị lại cảnh báo đăng nhập lần thứ hai
        if (error.message !== "Bạn chưa đăng nhập.") {
            console.error("Lỗi thêm giỏ hàng:", error);
            alert(error.message || "Có lỗi xảy ra khi thêm vào giỏ hàng!");
        }
    }
}

// CẬP NHẬT SỐ LƯỢNG
async function updateCart(maSanPham, input) {
    const oldQuantity = input.dataset.originalQuantity || input.defaultValue;
    const quantity = Number(input.value);

    if (!Number.isInteger(quantity) || quantity < 1) {
        alert("Số lượng phải là số nguyên lớn hơn 0!");
        input.value = oldQuantity;
        return;
    }

    try {
        const response = await fetch(
            storeUrl(`/api/cart/${encodeURIComponent(String(maSanPham))}`),
            {
                method: "PUT",
                headers: {
                    "Content-Type": "application/json",
                    "Accept": "application/json"
                },
                credentials: "same-origin",
                body: JSON.stringify({ quantity: quantity })
            }
        );

        const data = await readApiResponse(
            response,
            "Không thể cập nhật giỏ hàng!"
        );

        input.dataset.originalQuantity = String(quantity);
        input.defaultValue = String(quantity);

        updateCartCounters(data.total_quantity);
        updateCartPrices(data.total_price);

    } catch (error) {
        if (error.message !== "Bạn chưa đăng nhập.") {
            console.error("Lỗi cập nhật giỏ hàng:", error);
            alert(error.message || "Không thể cập nhật giỏ hàng!");
        }

        input.value = oldQuantity;
    }
}

// XÓA SẢN PHẨM
async function deleteCart(maSanPham) {
    if (!confirm("Bạn có chắc chắn muốn xóa sản phẩm này khỏi giỏ hàng không?")) {
        return;
    }

    try {
        const response = await fetch(
            storeUrl(`/api/cart/${encodeURIComponent(String(maSanPham))}`),
            {
                method: "DELETE",
                headers: {
                    "Accept": "application/json"
                },
                credentials: "same-origin"
            }
        );

        const data = await readApiResponse(
            response,
            "Không thể xóa sản phẩm khỏi giỏ hàng!"
        );

        // Xóa đúng dòng sản phẩm
        const cartItem = document.getElementById(`cart${maSanPham}`);
        if (cartItem) {
            cartItem.remove();
        }

        updateCartCounters(data.total_quantity);
        updateCartPrices(data.total_price);

        // Nếu giỏ hàng trống thì tải lại để hiển thị giao diện trống
        if (Number(data.total_quantity) === 0) {
            window.location.reload();
        }

    } catch (error) {
        if (error.message !== "Bạn chưa đăng nhập.") {
            console.error("Lỗi xóa sản phẩm:", error);
            alert(error.message || "Không thể xóa sản phẩm!");
        }
    }
}

// ĐẶT HÀNG
async function processCheckout() {
    const nameInput = document.getElementById("receiver-name");
    const phoneInput = document.getElementById("receiver-phone");
    const addressInput = document.getElementById("receiver-address");
    const paymentInput = document.getElementById("payment-method");

    if (!nameInput || !phoneInput || !addressInput || !paymentInput) {
        alert("Không tìm thấy đầy đủ thông tin đặt hàng.");
        return;
    }

    const name = nameInput.value.trim();
    const phone = phoneInput.value.trim();
    const address = addressInput.value.trim();
    const paymentMethod = paymentInput.value;

    const nameRegex = /^[a-zA-ZÀ-ỹ\s]{1,50}$/;

    if (!nameRegex.test(name)) {
        alert("Tên người nhận không hợp lệ.");
        nameInput.focus();
        return;
    }

    if (!/^(03|05|07|08|09)\d{8}$/.test(phone)) {
        alert("Số điện thoại không đúng định dạng Việt Nam.");
        phoneInput.focus();
        return;
    }

    if (address.length < 10) {
        alert("Vui lòng nhập địa chỉ cụ thể hơn (tối thiểu 10 ký tự).");
        addressInput.focus();
        return;
    }

    if (!confirm("Bạn có chắc chắn muốn đặt hàng không?")) {
        return;
    }

    const checkoutButton = document.getElementById("btn-checkout-now");

    try {
        if (checkoutButton) {
            checkoutButton.disabled = true;
            checkoutButton.textContent = "Đang xử lý...";
        }

        const response = await fetch(storeUrl("/api/checkout"), {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "Accept": "application/json"
            },
            credentials: "same-origin",
            body: JSON.stringify({
                name: name,
                phone: phone,
                address: address,
                payment_method: paymentMethod
            })
        });

        const data = await readApiResponse(
            response,
            "Đặt hàng thất bại!"
        );

        alert(data.message || "Đặt hàng thành công!");

        if (data.redirect) {
            window.location.href = data.redirect;
        } else {
            window.location.href = storeUrl("/");
        }

    } catch (error) {
        if (error.message !== "Bạn chưa đăng nhập.") {
            console.error("Lỗi đặt hàng:", error);
            alert(error.message || "Có lỗi xảy ra trong quá trình đặt hàng.");
        }

        if (checkoutButton) {
            checkoutButton.disabled = false;
            checkoutButton.textContent = "Đặt hàng";
        }
    }
}

// Cho phép gọi các hàm từ onclick trong HTML
window.addToCart = addToCart;
window.updateCart = updateCart;
window.deleteCart = deleteCart;
window.processCheckout = processCheckout;
