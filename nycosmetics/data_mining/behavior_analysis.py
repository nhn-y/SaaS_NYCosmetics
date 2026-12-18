
import pandas as pd

from nycosmetics.models import HanhVi, SanPham
from nycosmetics import app


# =========================================================
# 1. LẤY DỮ LIỆU HÀNH VI XEM + THÊM GIỎ HÀNG
# =========================================================

def load_behavior_dataframe(cua_hang_id):

    hanh_vis = HanhVi.query.filter(
        HanhVi.cua_hang_id == cua_hang_id,
        HanhVi.loaiHanhVi.in_([
            "XEM",
            "THEM_GIO_HANG"
        ])
    ).order_by(
        HanhVi.thoiGian.asc()
    ).all()

    data = []

    for hv in hanh_vis:

        # Chỉ lấy sản phẩm thuộc đúng cửa hàng
        product = hv.sanPham

        if not product:
            continue

        if product.cua_hang_id != cua_hang_id:
            continue

        data.append({
            "maHanhVi": hv.maHanhVi,
            "userId": hv.userId,
            "maSanPham": product.maSanPham,
            "loaiHanhVi": hv.loaiHanhVi,
            "thoiGian": hv.thoiGian
        })

    return pd.DataFrame(data)


# =========================================================
# 2. LẤY HÀNH VI CỦA MỘT USER
# =========================================================

def get_user_behavior_dataframe(
    user_id,
    cua_hang_id
):

    df = load_behavior_dataframe(cua_hang_id)

    if df.empty:
        return pd.DataFrame()

    df = df[
        df["userId"] == user_id
    ]

    return df


# =========================================================
# 3. TÍNH ĐIỂM QUAN TÂM SẢN PHẨM
# =========================================================

def calculate_product_interest(
    user_id,
    cua_hang_id
):

    df = get_user_behavior_dataframe(
        user_id=user_id,
        cua_hang_id=cua_hang_id
    )

    if df.empty:
        return pd.DataFrame()

    # Trọng số hành vi
    weights = {
        "XEM": 1,
        "THEM_GIO_HANG": 3
    }

    df["diem"] = df["loaiHanhVi"].map(weights)

    result = (
        df.groupby("maSanPham")
        .agg(
            soLanXem=(
                "loaiHanhVi",
                lambda x: (x == "XEM").sum()
            ),

            soLanThemGio=(
                "loaiHanhVi",
                lambda x: (x == "THEM_GIO_HANG").sum()
            ),

            diemQuanTam=(
                "diem",
                "sum"
            )
        )
        .reset_index()
    )

    result = result.sort_values(
        "diemQuanTam",
        ascending=False
    )

    return result


# =========================================================
# 4. LẤY DANH SÁCH SẢN PHẨM USER QUAN TÂM
# =========================================================

def get_interested_products(
    user_id,
    cua_hang_id,
    limit=4
):

    df = calculate_product_interest(
        user_id=user_id,
        cua_hang_id=cua_hang_id
    )

    if df.empty:
        return []

    product_ids = (
        df["maSanPham"]
        .head(limit)
        .tolist()
    )

    products = SanPham.query.filter(
        SanPham.maSanPham.in_(product_ids),
        SanPham.cua_hang_id == cua_hang_id,
        SanPham.trangThai == True
    ).all()

    product_map = {
        product.maSanPham: product
        for product in products
    }

    result = []

    for product_id in product_ids:

        if product_id in product_map:
            result.append(
                product_map[product_id]
            )

    return result


# =========================================================
# 5. KIỂM TRA
# =========================================================

if __name__ == "__main__":

    with app.app_context():

        cua_hang_id = 1
        user_id = 3

        df = load_behavior_dataframe(
            cua_hang_id=cua_hang_id
        )

        print("KIỂM TRA DỮ LIỆU HÀNH VI")
        print("Cửa hàng:", cua_hang_id)

        if df.empty:
            print("Không có dữ liệu hành vi.")

        else:
            print("Tổng số hành vi:", len(df))
            print("Số lượng theo loại:")
            print(df["loaiHanhVi"].value_counts())

        result = calculate_product_interest(
            user_id=user_id,
            cua_hang_id=cua_hang_id
        )

        print("\nĐIỂM QUAN TÂM CỦA USER")
        print("User:", user_id)
        print(result)
