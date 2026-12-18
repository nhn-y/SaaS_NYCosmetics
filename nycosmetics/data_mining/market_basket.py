
import pandas as pd

from mlxtend.preprocessing import TransactionEncoder
from mlxtend.frequent_patterns import apriori, association_rules

from nycosmetics.models import DonHang
from nycosmetics import app


# =========================================================
# 1. LẤY GIAO DỊCH THEO CỬA HÀNG
# =========================================================

def load_transactions(cua_hang_id):

    if cua_hang_id is None:
        raise ValueError("Phải truyền cua_hang_id để lấy giao dịch.")

    orders = DonHang.query.filter(
        DonHang.cua_hang_id == cua_hang_id,
        DonHang.trangThai.in_([
            "ChoXacNhan",
            "DaXacNhan",
            "DangGiao",
            "DaGiao",
            "HoanThanh",
            "DaHuy"
        ])
    ).all()

    transactions = []

    for order in orders:

        products = set()

        for detail in order.chiTietDonHangs:

            product = detail.sanPham

            if not product:
                continue

            # Đảm bảo sản phẩm thuộc đúng cửa hàng
            if product.cua_hang_id != cua_hang_id:
                continue

            products.add(product.maSanPham)

        if len(products) >= 2:
            transactions.append(list(products))

    return transactions


# =========================================================
# 2. ONE-HOT ENCODING
# =========================================================

def encode_transactions(transactions):

    if not transactions:
        return pd.DataFrame()

    te = TransactionEncoder()

    encoded_array = te.fit(
        transactions
    ).transform(
        transactions
    )

    df = pd.DataFrame(
        encoded_array,
        columns=te.columns_
    )

    return df


# =========================================================
# 3. APRIORI
# =========================================================

def run_apriori(df):

    if df.empty:
        return pd.DataFrame()

    frequent_itemsets = apriori(
        df,
        min_support=0.05,
        use_colnames=True
    )

    return frequent_itemsets


# =========================================================
# 4. ASSOCIATION RULES
# =========================================================

def generate_rules(
    frequent_itemsets,
    transaction_count
):

    if frequent_itemsets.empty:
        return pd.DataFrame()

    rules = association_rules(
        frequent_itemsets,
        metric="confidence",
        min_threshold=0.3,
        num_itemsets=transaction_count
    )

    return rules


# =========================================================
# 5. LỌC RULE
# =========================================================

def filter_rules(rules):

    if rules.empty:
        return pd.DataFrame()

    rules = rules[
        (rules["confidence"] >= 0.3)
        &
        (rules["lift"] > 1)
    ]

    rules = rules.sort_values(
        [
            "lift",
            "confidence"
        ],
        ascending=False
    )

    return rules


# =========================================================
# 6. LẤY LUẬT KẾT HỢP THEO CỬA HÀNG
# =========================================================

def get_apriori_rules(cua_hang_id):

    if cua_hang_id is None:
        raise ValueError("Phải truyền cua_hang_id.")

    transactions = load_transactions(
        cua_hang_id=cua_hang_id
    )

    if not transactions:
        return pd.DataFrame()

    df_transactions = encode_transactions(
        transactions
    )

    if df_transactions.empty:
        return pd.DataFrame()

    frequent_itemsets = run_apriori(
        df_transactions
    )

    if frequent_itemsets.empty:
        return pd.DataFrame()

    rules = generate_rules(
        frequent_itemsets,
        len(df_transactions)
    )

    if rules.empty:
        return pd.DataFrame()

    return filter_rules(rules)


# =========================================================
# 7. LẤY DANH SÁCH SẢN PHẨM GỢI Ý
# =========================================================

def get_recommended_product_ids(
    ma_san_pham,
    cua_hang_id,
    limit=4
):

    if cua_hang_id is None:
        raise ValueError("Phải truyền cua_hang_id.")

    if limit <= 0:
        return []

    rules = get_apriori_rules(
        cua_hang_id=cua_hang_id
    )

    if rules.empty:
        return []

    recommended_ids = []

    for _, rule in rules.iterrows():

        antecedents = rule["antecedents"]
        consequents = rule["consequents"]

        if ma_san_pham not in antecedents:
            continue

        for product_id in consequents:

            if product_id == ma_san_pham:
                continue

            if product_id not in recommended_ids:
                recommended_ids.append(product_id)

            if len(recommended_ids) >= limit:
                return recommended_ids

    return recommended_ids


# =========================================================
# 8. KIỂM TRA
# =========================================================

if __name__ == "__main__":

    with app.app_context():

        cua_hang_id = 1
        test_product = "SP000003"

        # Bước 1: lấy giao dịch của cửa hàng
        transactions = load_transactions(
            cua_hang_id=cua_hang_id
        )

        print("CỬA HÀNG:", cua_hang_id)
        print("Số giao dịch:", len(transactions))

        # Bước 2: One-hot Encoding
        df_transactions = encode_transactions(
            transactions
        )

        print("\nDỮ LIỆU ONE-HOT:")
        print(df_transactions.head(10))
        print("Kích thước:", df_transactions.shape)

        if not df_transactions.empty:

            # Bước 3: Apriori
            frequent_itemsets = run_apriori(
                df_transactions
            )

            print("\nCÁC TẬP SẢN PHẨM PHỔ BIẾN:")
            print(frequent_itemsets)

            # Bước 4: Association Rules
            rules = generate_rules(
                frequent_itemsets,
                len(df_transactions)
            )

            print("\nASSOCIATION RULES:")

            if not rules.empty:
                print(
                    rules[
                        [
                            "antecedents",
                            "consequents",
                            "support",
                            "confidence",
                            "lift"
                        ]
                    ]
                )

            # Bước 5: Lọc Rules
            filtered_rules = filter_rules(rules)

            print("\nRULE SAU KHI LỌC:")

            if not filtered_rules.empty:
                print(
                    filtered_rules[
                        [
                            "antecedents",
                            "consequents",
                            "support",
                            "confidence",
                            "lift"
                        ]
                    ]
                )

        # Bước 6: Lấy sản phẩm gợi ý
        recommendations = get_recommended_product_ids(
            ma_san_pham=test_product,
            cua_hang_id=cua_hang_id,
            limit=4
        )

        print("\nSẢN PHẨM GỢI Ý")
        print("Sản phẩm đang xem:", test_product)
        print("Sản phẩm gợi ý:", recommendations)
