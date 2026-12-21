
async function readJsonResponse(response) {
    const responseText = await response.text();

    try {
        return JSON.parse(responseText);
    } catch (error) {
        console.error("HTTP Status:", response.status);
        console.error("Response từ Flask:", responseText);

        throw new Error(
            `Server trả về dữ liệu không hợp lệ (HTTP ${response.status}). Kiểm tra Flask Terminal và Console.`
        );
    }
}

async function startForgotPassword() {

    // Lấy loại tài khoản đang chọn trên form đăng nhập
    const accountType = document.querySelector(
        'select[name="account_type"]'
    ).value;

    // BƯỚC 1: Nhập username và email
    const { value: userInfo } = await Swal.fire({
        title: 'Quên mật khẩu?',
        html: `
            <p style="font-size:14px;color:#666">
                Nhập Username và Email đã đăng ký
                để nhận mã OTP.
            </p>

            <input id="swal-username"
                   class="swal2-input"
                   placeholder="Tên đăng nhập">

            <input id="swal-email"
                   type="email"
                   class="swal2-input"
                   placeholder="Email đăng ký">
        `,
        focusConfirm: false,
        showCancelButton: true,
        confirmButtonText: 'Gửi mã OTP',
        cancelButtonText: 'Hủy',
        confirmButtonColor: '#13c54a',
        showLoaderOnConfirm: true,

        preConfirm: async () => {
            const username = document.getElementById(
                'swal-username'
            ).value.trim();

            const email = document.getElementById(
                'swal-email'
            ).value.trim();

            if (!username || !email) {
                Swal.showValidationMessage(
                    'Vui lòng nhập đầy đủ Username và Email!'
                );
                return false;
            }

            try {
                const response = await fetch(
                    '/api/nysaas/send-otp',
                    {
                        method: 'POST',
                        headers: {
                            'Content-Type': 'application/json'
                        },
                        body: JSON.stringify({
                            username: username,
                            email: email,
                            account_type: accountType
                        })
                    }
                );

                const data = await readJsonResponse(response);

                if (!response.ok || !data.success) {
                    throw new Error(
                        data.message || "Không thể gửi mã OTP!"
                    );
                }

                return {
                    username: username,
                    email: email
                };

            } catch (error) {
                Swal.showValidationMessage(error.message);
                return false;
            }
        }
    });

    if (!userInfo) return;

    // BƯỚC 2: Nhập OTP và mật khẩu mới
    const { value: isSuccess } = await Swal.fire({
        title: 'Đặt lại mật khẩu',

        html: `
            <p style="font-size:14px;color:#666">
                Mã OTP đã được gửi tới
                <b>${userInfo.email}</b>
            </p>

            <input id="swal-otp"
                   type="text"
                   inputmode="numeric"
                   maxlength="6"
                   class="swal2-input"
                   placeholder="Mã OTP 6 số">

            <input id="swal-pass"
                   type="password"
                   class="swal2-input"
                   placeholder="Mật khẩu mới">

            <input id="swal-confirm-pass"
                   type="password"
                   class="swal2-input"
                   placeholder="Nhập lại mật khẩu mới">
        `,

        focusConfirm: false,
        showCancelButton: true,
        confirmButtonText: 'Xác nhận đổi',
        cancelButtonText: 'Hủy',
        confirmButtonColor: '#13c54a',
        showLoaderOnConfirm: true,

        preConfirm: async () => {
            const otp = document.getElementById(
                'swal-otp'
            ).value.trim();

            const newPassword = document.getElementById(
                'swal-pass'
            ).value;

            const confirmPassword = document.getElementById(
                'swal-confirm-pass'
            ).value;

            if (!otp || !newPassword || !confirmPassword) {
                Swal.showValidationMessage(
                    'Vui lòng nhập đầy đủ thông tin!'
                );
                return false;
            }

            if (!/^\d{6}$/.test(otp)) {
                Swal.showValidationMessage(
                    'OTP phải gồm 6 chữ số!'
                );
                return false;
            }

            if (newPassword !== confirmPassword) {
                Swal.showValidationMessage(
                    'Mật khẩu nhập lại không khớp!'
                );
                return false;
            }

            try {
                const response = await fetch(
                    '/api/nysaas/verify-reset',
                    {
                        method: 'POST',
                        headers: {
                            'Content-Type': 'application/json'
                        },
                        body: JSON.stringify({
                            username: userInfo.username,
                            email: userInfo.email,
                            account_type: accountType,
                            otp: otp,
                            new_password: newPassword,
                            confirm_password: confirmPassword
                        })
                    }
                );

                const data = await readJsonResponse(response);

                if (!response.ok || !data.success) {
                    throw new Error(
                        data.message || "Không thể đổi mật khẩu!"
                    );
                }

                return true;

            } catch (error) {
                Swal.showValidationMessage(error.message);
                return false;
            }
        }
    });

    // BƯỚC 3: Thông báo thành công
    if (isSuccess) {
        await Swal.fire({
            icon: 'success',
            title: 'Thành công!',
            text: 'Mật khẩu đã được thay đổi. Vui lòng đăng nhập lại!',
            confirmButtonColor: '#13c54a'
        });
    }
}
