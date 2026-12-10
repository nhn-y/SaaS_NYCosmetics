function processCheckout() {
    const name = document.getElementById("receiver-name").value.trim();
    const phone = document.getElementById("receiver-phone").value.trim();
    const address = document.getElementById("receiver-address").value.trim();
    const paymentMethod = document.getElementById("payment-method").value;

    // Kiểm tra thông tin người nhận
    const nameRegex = /^[a-zA-ZÀ-ỹ\s]{1,50}$/;

    if (!nameRegex.test(name)) {
        alert("Tên người nhận không hợp lệ.");
        return;
    }

    if (!/^(03|05|07|08|09)\d{8}$/.test(phone)) {
        alert("Số điện thoại không đúng định dạng VN.");
        return;
    }

    if (address.length < 10) {
        alert("Vui lòng nhập địa chỉ cụ thể hơn (tối thiểu 10 ký tự).");
        return;
    }

    if (!confirm("Bạn có chắc chắn muốn đặt hàng không?")) {
        return;
    }

    fetch("/api/checkout", {
        method: "POST",
        headers: {
            "Content-Type": "application/json"
        },
        body: JSON.stringify({
            name: name,
            phone: phone,
            address: address,
            payment_method: paymentMethod
        })
    })
    .then(async res => {
        const data = await res.json();

        if (!res.ok || data.status !== 200) {
            throw new Error(data.message || "Đặt hàng thất bại!");
        }

        return data;
    })
    .then(data => {
        alert(data.message);

        if (data.redirect) {
            window.location.href = data.redirect;
        } else {
            window.location.href = "/";
        }
    })
    .catch(err => {
        console.error("Lỗi đặt hàng:", err);
        alert(err.message || "Có lỗi xảy ra trong quá trình đặt hàng.");
    });
}

function addToCart(maSanPham, tenSanPham, giaBan, hinhAnh, maDanhMuc) {
    fetch('/api/cart', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            "maSanPham": maSanPham,
            "tenSanPham": tenSanPham,
            "giaBan": giaBan,
            "hinhAnh": hinhAnh,
            "maDanhMuc": maDanhMuc
        })
    })
    .then(res => res.json())
    .then(data => {
        if (data.status === 401) {
            alert(data.message);
            window.location.href = "/login";
            return;
        }

        if (data.status === 200) {
            let counters = document.getElementsByClassName("cart-counter");

            for (let i = 0; i < counters.length; i++) {
                counters[i].innerText = data.total_quantity;
            }

            alert("Đã thêm sản phẩm vào giỏ hàng!");
        }
    })
    .catch(err => {
        console.error("Lỗi:", err);
        alert(" Có lỗi xảy ra khi thêm vào giỏ hàng!");
    });
}


function updateCart(maSanPham, obj) {
    const oldQuantity = obj.dataset.originalQuantity || obj.defaultValue;
    const quantity = parseInt(obj.value, 10);

    if (!Number.isInteger(quantity) || quantity < 1) {
        alert("Số lượng phải là số nguyên lớn hơn 0!");
        obj.value = oldQuantity;
        return;
    }

    fetch(`/api/cart/${encodeURIComponent(maSanPham)}`, {
        method: "PUT",
        headers: {
            "Content-Type": "application/json"
        },
        body: JSON.stringify({
            quantity: quantity
        })
    })
    .then(async res => {
        const data = await res.json();

        if (!res.ok || data.success === false) {
            throw new Error(data.message || "Không thể cập nhật giỏ hàng!");
        }

        return data;
    })
    .then(data => {
        // Cập nhật số lượng ban đầu để dùng khi chỉnh sửa lần tiếp theo
        obj.dataset.originalQuantity = quantity;
        obj.defaultValue = quantity;

        // Cập nhật tổng số lượng
        document.querySelectorAll(".cart-counter").forEach(el => {
            el.innerText = data.total_quantity;
        });

        // Cập nhật tổng tiền ở tất cả vị trí
        document.querySelectorAll(".cart-price, .cart-new-price").forEach(el => {
            el.innerText =
                Number(data.total_price).toLocaleString("vi-VN") + " VNĐ";
        });
    })
    .catch(err => {
        alert(err.message);
        obj.value = oldQuantity;
        console.error("Lỗi cập nhật giỏ hàng:", err);
    });
}


function deleteCart(maSanPham) {
    if (!confirm("Bạn có chắc chắn muốn xóa sản phẩm này không?")) {
        return;
    }

    fetch(`/api/cart/${encodeURIComponent(maSanPham)}`, {
        method: "DELETE"
    })
    .then(async res => {
        const data = await res.json();

        if (!res.ok || data.success === false) {
            throw new Error(data.message || "Không thể xóa sản phẩm!");
        }

        return data;
    })
    .then(data => {
        // Xóa dòng sản phẩm khỏi giao diện
        const cartItem = document.getElementById(`cart${maSanPham}`);
        if (cartItem) {
            cartItem.remove();
        }

        // Cập nhật tổng số lượng
        document.querySelectorAll(".cart-counter").forEach(el => {
            el.innerText = data.total_quantity;
        });

        // Cập nhật tổng tiền
        document.querySelectorAll(".cart-price, .cart-new-price").forEach(el => {
            el.innerText =
                Number(data.total_price).toLocaleString("vi-VN") + " VNĐ";
        });

        // Hiển thị trạng thái giỏ hàng trống nếu không còn sản phẩm
        if (data.total_quantity === 0) {
            location.reload();
        }
    })
    .catch(err => {
        alert(err.message);
        console.error("Lỗi xóa sản phẩm:", err);
    });
}

window.addToCart = addToCart;
window.updateCart = updateCart;
window.deleteCart = deleteCart;
window.processCheckout = processCheckout;