# NYSaaS

Hệ thống SaaS Quản lý bán hàng có chức năng gợi ý sản phẩm.

## I. Giới thiệu

NYSaaS là hệ thống quản lý bán hàng theo mô hình Software as a Service (SaaS), cho phép nhiều cửa hàng hoạt động độc lập trên cùng một nền tảng. Hệ thống cung cấp các chức năng quản lý sản phẩm, danh mục, thương hiệu, khách hàng, nhân viên, đơn hàng, nhập – xuất kho và thanh toán.

NYSaaS được phát triển bằng Flask, sử dụng MySQL trên Amazon RDS để lưu trữ dữ liệu và triển khai trên AWS với EC2, Application Load Balancer (ALB), Amazon S3 và VPC. Kiến trúc triển khai trên hai Availability Zones giúp phân phối lưu lượng truy cập, tăng khả năng sẵn sàng và hỗ trợ mở rộng hệ thống.

## II. Các chức năng hệ thống

1. ### Người dùng của NYSaaS
* Đăng ký và đăng nhập
* Xem và đăng ký gói dịch vụ
* Tạo và Quản lý cửa hàng
* Xem Lịch sử đăng ký gói dịch vụ
* Xem, sửa tài khoản



### 2\. Quản trị viên của NYSaaS

* Quản lý thanh toán
* Quản lý cửa hàng
* Quản lý gói dịch vụ
* Quản lý tài khoản



### 3\. Khách hàng của cửa hàng

* Đăng ký và đăng nhập
* Xem danh sách sản phẩm
* Tìm kiếm sản phẩm
* Lọc sản phẩm theo danh mục và thương hiệu
* Xem chi tiết sản phẩm
* Thêm sản phẩm vào giỏ hàng
* Đặt hàng
* Theo dõi lịch sử mua hàng
* Xem sản phẩm được gợi ý

### 4\. Nhân viên / Quản trị viên của cửa hàng

* Quản lý sản phẩm
* Quản lý đơn hàng
* Quản lý tài khoản
* Tạo đơn hàng
* Theo dõi số lượng tồn kho
* Xem báo cáo

### 5\. Khai phá dữ liệu

* Phân tích dữ liệu giao dịch
* Market Basket Analysis
* Thuật toán Apriori
* Sinh luật kết hợp
* Gợi ý sản phẩm thường được mua cùng

## III. Công nghệ sử dụng

* Python 3.11
* Flask
* MySQL
* SQLAlchemy
* pandas
* scikit-learn
* mlxtend
* HTML/CSS/JavaScript
* Bootstrap

## IV. Hướng dẫn cài đặt

1. ### Chạy trên máy local
* Bước 1: Sao chép mã nguồn dự án về máy tính.



Trong MySQL Workbench:

* Bước 2: Tạo cơ sở dữ liệu cho hệ thống bằng lệnh:
CREATE DATABASE nysaasdb



Trong Pycharm:

* Bước 3: Mở Command Prompt. Tạo môi trường ảo bằng lệnh:
python -m venv .venv
* Bước 4: Cài đặt các thư viện bằng lệnh:
pip install -r requirements.txt
* Bước 5: Run file seed\_data.py để tạo các bảng và dữ liệu mẫu
* Bước 6: Chạy hệ thống bằng cách run file index.py



### 2\. Chạy trên AWS

* Bước 1: Sao chép mã nguồn dự án về máy tính.



* Bước 2: Tạo và cấu hình mạng trên AWS

\- Tạo VPC nysaas-vpc với địa chỉ IP 172.16.0.0/16.

\- Tạo hai Availability Zones, mỗi vùng gồm Public Subnet và Private Subnet.

\- Tạo và gắn Internet Gateway vào VPC.

\- Cấu hình Public Route Table để định tuyến Internet thông qua Internet Gateway.

\- Cấu hình Private Route Table và S3 Gateway Endpoint để các EC2 trong Private Subnet có thể truy cập S3.

\- Tạo các Security Group để kiểm soát lưu lượng giữa ALB, EC2 và RDS.



* Bước 3: Tạo cơ sở dữ liệu Amazon RDS

\- Truy cập dịch vụ Amazon RDS trên AWS Console.

\- Tạo DB Subnet Group gồm hai Private Subnet thuộc hai Availability Zones.

\- Tạo cơ sở dữ liệu MySQL với tên nysaasdb.

\- Cấu hình RDS ở chế độ không cho phép truy cập công khai (Publicly accessible: No).

\- Cấu hình Security Group cho phép kết nối TCP port 3306 từ Security Group của EC2.



* Bước 4: Tạo và cấu hình Amazon S3

\- Tạo S3 Bucket có tên nysaas.

\- Bật Block Public Access để bảo vệ dữ liệu.

\- Tạo thư mục deployments/ và tải lên mã nguồn đã nén (NYCosmetics.zip)

\- Tạo thư mục stores/ để lưu trữ tài nguyên hình ảnh của các cửa hàng.



* Bước 5: Chuẩn bị máy chủ EC2

\- Tạo EC2 nysaas-build-server sử dụng Ubuntu Server.

\- Cấu hình IAM Role LabRole để máy chủ có quyền truy cập các tài nguyên AWS cần thiết.

\- Kết nối EC2 thông qua SSH.

\- Copy nội dung file script\_build\_ec2.txt để cấu hình User Data



* Bước 6: Tạo AMI cho ứng dụng

\- Tạo Amazon Machine Image (AMI) nysaas-app-image từ EC2 đã cấu hình hoàn chỉnh.

\- Sử dụng AMI nysaas-app-image làm bản mẫu để triển khai các máy chủ ứng dụng.



* Bước 7: Triển khai các EC2 ứng dụng

\- Khởi chạy 4 EC2 từ AMI nysaas-app-image.

\- Phân bố các EC2 vào hai Private Subnet thuộc hai Availability Zones.

\- Gán IAM Role LabRole và Security Group nysaas-ec2-security-group.

\- Copy nội dung file script\_private\_ec2.txt để cấu hình User Data

\- Kết nối và kiểm tra trạng thái hoạt động của ứng dụng trên từng EC2 bằng lệnh:

sudo systemctl status nysaas

curl -I http://127.0.0.1:5000/



* Bước 8: Tạo Application Load Balancer

\- Tạo Target Group nysaas-app-target-group với giao thức HTTP và port 5000.

\- Đăng ký 4 EC2 vào Target Group.

\- Tạo Application Load Balancer nysaas-alb ở chế độ Internet-facing.

\- Chọn hai Public Subnet thuộc hai Availability Zones.

\- Cấu hình Listener HTTP port 80 chuyển tiếp yêu cầu đến Target Group.



* Bước 9: Kiểm tra hệ thống

\- Kiểm tra trạng thái các EC2 trong Target Group, đảm bảo cả 4 máy chủ đều ở trạng thái Healthy.

\- Truy cập hệ thống thông qua DNS Name của Application Load Balancer: http://<ALB-DNS-NAME>

\- Kiểm tra các chức năng đăng nhập, quản lý sản phẩm, khách hàng, nhân viên, đơn hàng và kho hàng.

\- Kiểm tra khả năng truy cập dữ liệu dùng chung trên Amazon RDS khi các yêu cầu được phân phối đến những EC2 khác nhau.



* Bước 10: Kết nối và quản lý cơ sở dữ liệu

\- Sử dụng MySQL Workbench để quản lý cơ sở dữ liệu Amazon RDS thông qua SSH Tunnel từ EC2 nysaas-build-server`.

\- Sau khi hoàn tất công việc quản trị cơ sở dữ liệu, có thể dừng EC2 nysaas-build-server để hạn chế chi phí vận hành.

