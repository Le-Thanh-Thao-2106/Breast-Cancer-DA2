# BreastCare SVM · Breast-Cancer-DA2

BreastCare là ứng dụng học tập và nghiên cứu dùng SVM để phân loại mẫu trong bộ dữ liệu
Wisconsin Diagnostic Breast Cancer (WDBC). Ứng dụng hỗ trợ phân tích một mẫu, phân tích
tệp nhiều mẫu, so sánh các kernel và xem lịch sử theo tài khoản.

| Thành phần | Vai trò | Địa chỉ |
| --- | --- | --- |
| BreastCare | Trang Tổng quan, phân tích và quản trị | [Mở BreastCare](https://breast-cancer-da2.onrender.com/) |
| Identity Center | Đăng ký, đăng nhập, danh sách ứng dụng và cấp quyền | [Mở Identity Center](https://thanhthao-identity-sso.onrender.com/) |
| FastAPI | Xác thực, dự đoán, lịch sử và quản trị | [Tài liệu API](https://breast-cancer-da2-api.onrender.com/docs) |
| PostgreSQL trên Supabase | Lưu hồ sơ cục bộ, phiên BreastCare và lịch sử | Kết nối qua biến môi trường `DATABASE_URL` của backend |

## Cấu trúc thư mục

Repo BreastCare chứa frontend và API riêng. Identity Center vận hành trên dịch vụ độc lập.

```text
Breast-Cancer-DA2/
├── README.md
├── render.yaml
├── frontend/
│   ├── index.html, analysis.html, batch.html, history.html
│   ├── statistics.html, compare.html, model.html
│   ├── profile.html, admin.html, author.html
│   ├── login.html, register.html, launch.html
│   ├── js/
│   │   ├── pages/
│   │   │   ├── dashboard.js, analysis.js, research-samples.js
│   │   │   ├── batch.js, history.js, statistics.js
│   │   │   └── compare.js, profile.js, admin.js
│   │   ├── session/
│   │   │   └── auth.js, launch.js, user-storage.js
│   │   └── shared/
│   │       ├── navigation.js, theme.js
│   │       └── batch-results.js, cloud-history.js, features-vi.js
│   ├── css/
│   │   ├── style.css, modern.css, studio.css, components.css
│   │   └── research-layout.css, workspace-layout.css, session-transition.css
│   └── assets/
│       ├── images/admin_avatar.jpg
│       └── samples/
│           ├── breast-cancer-mau-20-dong.csv
│           └── breast-cancer-mau-co-nhan.csv
└── backend/
    ├── app/
    │   ├── __init__.py
    │   ├── main.py
    │   ├── accounts.py
    │   └── admin_activity.py
    ├── artifacts/
    │   ├── breast_cancer_svm.joblib
    │   └── metadata.json
    ├── scripts/
    │   ├── train.py
    │   └── check_predict.py
    ├── tests/
    │   └── test_api.py
    ├── supabase_accounts.sql
    ├── supabase_identity_portal.sql
    ├── supabase_history.sql
    ├── supabase_batch_600.sql
    └── requirements.txt
```

### `breast-cancer-svm/frontend/`

Các trang HTML nằm ở gốc `frontend/` để giữ nguyên URL trên Render.
JavaScript được đặt theo vai trò trong `js/pages/`, `js/session/` và `js/shared/`.

| Trang hoặc thư mục | Tệp chính và vai trò |
| --- | --- |
| Tổng quan | `index.html` và `js/pages/dashboard.js` hiển thị thông tin mô hình và thống kê hoạt động. |
| Phân tích một mẫu | `analysis.html` và `js/pages/analysis.js` xử lý 30 đặc trưng theo ba tab Mean, Error, Worst. `js/pages/research-samples.js` cung cấp 10 mẫu, mỗi nhãn có 5 mẫu. |
| Phân tích tệp | `batch.html` và `js/pages/batch.js` đọc CSV, TXT, XLSX hoặc XLS tối đa 600 mẫu. Tệp có nhãn hỗ trợ đối chiếu kết quả và xuất CSV. |
| Lịch sử và thống kê | `history.html`, `statistics.html`, `js/pages/history.js` và `js/pages/statistics.js` hiển thị dữ liệu theo tài khoản. |
| So sánh mô hình | `compare.html`, `model.html` và `js/pages/compare.js` trình bày WDBC và so sánh Linear, RBF, Polynomial, Sigmoid. |
| Hồ sơ và quản trị | `profile.html`, `admin.html`, `js/pages/profile.js` và `js/pages/admin.js` xử lý hồ sơ, đổi mật khẩu, danh sách tài khoản và lịch sử hệ thống. |
| Phiên đăng nhập | `login.html`, `register.html`, `launch.html` và `js/session/` chuyển sang Identity Center, thực hiện PKCE và quản lý phiên BreastCare theo tab. |
| Mã dùng chung | `js/shared/navigation.js` tạo menu dùng chung và đánh dấu trang hiện tại. `theme.js` quản lý chế độ sáng/tối. `features-vi.js`, `batch-results.js` và `cloud-history.js` dùng chung cho các trang nghiên cứu. |
| Giao diện | `css/` chứa lớp nền, bố cục và kiểu cho thành phần giao diện. `components.css` gom kiểu bảng, thẻ, nút, các điều khiển và quy tắc giao diện dùng chung. |
| Ảnh và dữ liệu mẫu | `assets/images/` có ảnh dùng ở trang tác giả. `assets/samples/` chứa tệp CSV mẫu cho hai chế độ phân tích. |

Trong WDBC, **nhãn 0 là ác tính (malignant)** và **nhãn 1 là lành tính (benign)**.
Chế độ tệp có nhãn dùng nhãn gốc để tính số đúng, sai, tỷ lệ khớp và số sai theo từng nhãn.

### `breast-cancer-svm/backend/`

| Đường dẫn | Nội dung |
| --- | --- |
| [`app/main.py`](backend/app/main.py) | Khởi tạo FastAPI và CORS, nạp mô hình, xử lý dự đoán, benchmark SVM, lịch sử phân tích và thống kê tổng hợp. |
| [`app/accounts.py`](backend/app/accounts.py) | Trao đổi mã SSO, đọc hồ sơ và kết thúc phiên BreastCare. |
| [`app/admin_activity.py`](backend/app/admin_activity.py) | API quản trị dành cho UUID được cấu hình, hỗ trợ tìm tài khoản, phân trang và xem lịch sử theo người dùng. |
| [`artifacts/`](backend/artifacts/) | Tệp mô hình đã huấn luyện và metadata, gồm danh sách đặc trưng, phiên bản và thông tin mô hình. |
| [`scripts/train.py`](backend/scripts/train.py) | Huấn luyện mô hình từ WDBC của scikit-learn và ghi mô hình cùng metadata vào `artifacts/`. |
| [`scripts/check_predict.py`](backend/scripts/check_predict.py) | Gửi một mẫu WDBC đến endpoint dự đoán trên Render và in phản hồi. |
| [`tests/test_api.py`](backend/tests/test_api.py) | Kiểm thử API, gồm dữ liệu đầu vào, giới hạn 600 mẫu, kiểm tra nhãn và yêu cầu xác thực. |
| [`requirements.txt`](backend/requirements.txt) | Thư viện Python cho API, mô hình, kết nối PostgreSQL và kiểm thử. |

## Luồng sử dụng và dữ liệu

1. Trang chủ BreastCare dùng lại phiên cục bộ còn hạn trong tab hiện tại.
2. Khi cần phiên mới, BreastCare tự chuyển sang Identity Center. Người dùng đăng nhập khi chưa có phiên SSO và cấp quyền BreastCare ở lần đầu truy cập.
3. BreastCare đổi mã PKCE dùng một lần lấy phiên cục bộ rồi mở Tổng quan.
4. Tại trang Hồ sơ, người dùng có thể mở Identity Center để đổi mật khẩu.

### Các tệp SQL của backend

| Tệp | Dùng khi nào |
| --- | --- |
| [`supabase_accounts.sql`](backend/supabase_accounts.sql) | Thiết lập cơ sở dữ liệu BreastCare. Tạo schema riêng và các bảng tài khoản, phiên BreastCare, mã một lần, giới hạn thử đăng nhập và lịch sử. |
| [`supabase_identity_portal.sql`](backend/supabase_identity_portal.sql) | Schema lịch sử dùng cho quá trình chuyển tài khoản sang dịch vụ Identity Center độc lập. |
| [`supabase_history.sql`](backend/supabase_history.sql) | Tạo riêng bảng lưu lịch sử `public.bc_analysis_sessions` và các chỉ mục. File thiết lập chính ở trên cũng tạo bảng này. |
| [`supabase_batch_600.sql`](backend/supabase_batch_600.sql) | Nâng giới hạn lưu lịch sử tệp từ 200 lên 600 mẫu cho cơ sở dữ liệu cũ. Backend có thể áp dụng khi lưu tệp trên 200 mẫu nếu có quyền sửa bảng. |

Với cơ sở dữ liệu mới, chạy `supabase_accounts.sql`. API tạo bảng `sso_members` và `sso_sessions` trong schema `breastcare_private` khi xử lý phiên đầu tiên. Giữ dữ liệu lịch sử khi nâng cấp.

### Các nhóm API chính

| Endpoint | Chức năng |
| --- | --- |
| `GET /health`, `GET /metadata` | Kiểm tra API và thông tin mô hình. |
| `POST /predict`, `POST /predict/batch` | Dự đoán bằng mô hình mặc định. |
| `POST /predict/compare`, `POST /predict/batch/compare`, `GET /benchmark` | Dự đoán theo kernel được chọn và xem chỉ số so sánh. |
| `POST /account/sso/exchange` | Đổi mã Identity Center lấy phiên BreastCare. |
| `GET /account/profile`, `POST /account/logout` | Xem hồ sơ và kết thúc phiên BreastCare. |
| `/history/sessions`, `/history/sessions/{id}` | Lưu, xem danh sách, xem chi tiết và xóa phiên phân tích của tài khoản. |
| `/admin/users`, `/admin/activity/*`, `/admin/overview`, `/admin/statistics` | Danh sách người dùng, hoạt động và thống kê dành cho quản trị viên. |

## Chạy và triển khai

### Chạy backend và kiểm thử

Từ thư mục `breast-cancer-svm/`, chạy:

```powershell
cd backend
python -m pip install -r requirements.txt
python -m pytest -q
python -m uvicorn app.main:app --reload
```

API cục bộ có tài liệu tại `http://127.0.0.1:8000/docs`. Để gọi các API tài khoản và lịch sử
có dữ liệu, đặt `DATABASE_URL` trong môi trường chạy backend. Frontend hiện cấu hình URL Render.
Kiểm thử toàn bộ luồng bằng hai frontend cục bộ cần cấu hình đồng bộ URL dịch vụ và origin được phép
ở hai frontend và backend.

### Triển khai trên Render

| Dịch vụ | Repo | Cấu hình |
| --- | --- | --- |
| BreastCare Static Site | `Breast-Cancer-DA2` | Nhánh `main`, Publish Directory `frontend/`. |
| BreastCare API Web Service | `Breast-Cancer-DA2` | Root Directory `backend`, Build Command `pip install -r requirements.txt`, Start Command `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, Health Check Path `/health`. |
| Identity Center | Dịch vụ SSO độc lập | Cấu hình `BREASTCARE_SSO_URL` và `DA2_IDENTITY_SECRET` trên API BreastCare để trao đổi mã đăng nhập. |

- Đặt `DATABASE_URL` trong **Environment** của API Web Service. Trên Supabase, vào **Connect → Session pooler** để sao chép URI PostgreSQL dùng SSL.
- Đặt `DA2_ADMIN_USER_ID` bằng UUID của tài khoản quản trị trên Identity Center.
- [`render.yaml`](render.yaml) mô tả cấu hình Web Service API. Sau khi triển khai, mở
  [`/health`](https://breast-cancer-da2-api.onrender.com/health) để kiểm tra API đã nạp mô hình,
  rồi thử đăng nhập và mở BreastCare để xác minh luồng qua PostgreSQL.
