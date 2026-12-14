# Turbojet Studio · Sprint 7

## Từ nhiệm vụ đến phát hành

DesignFactory tạo bản nháp từ MissionSpec. PreliminarySizingEngine đề xuất kích thước,
FastMDAPipeline giải trạng thái và NSGA2Optimizer so sánh ứng viên. Các giá trị người
dùng khóa và nguồn ParameterSource được hiển thị theo chặng trong menu Workflow.
Chọn số 01–12 để xem đầu vào, kết quả, lỗi và việc cần làm tiếp theo.

Thanh 26 px chỉ cập nhật chẩn đoán nhẹ. Mở chặng 08, 10 hoặc 12 để dựng lại
hình học và rà soát chế tạo. Các chặng có thể được xem độc lập. Trạng thái chặng 12
phụ thuộc vào bằng chứng và điều kiện phát hành, không dựa vào số chặng đã bấm.

## Lưu và mở

Chọn **Workflow → Save Project Folder...** và một thư mục trống. Sau lần lưu đầu,
dùng **Open Project Folder...** để tiếp tục trên chuỗi sự kiện đã lưu. Thư mục chứa
project.json tương thích với project_io, mission.json, revisions, geometry, analyses,
evidence, manufacturing, reports và audit. Các thư mục kết quả dùng làm đích xuất
theo lựa chọn. Mỗi bản lưu có một bản sao trong revisions theo bundle_sha256.

Khi mở, ProjectWorkspace kiểm tra bundle, nhiệm vụ, bản sao revision, chuỗi JSONL
và sự kiện WORKSPACE_SAVE. Chuỗi băm phát hiện sai lệch so với mốc đã lưu.
Để phát hiện việc thay thế toàn bộ thư mục, cần giữ mốc băm bên ngoài thư mục.

## Hình học và BOM

* HotOperatingGeometry lấy lưới MANUFACTURING từ GeometryBuilder. Mô hình dùng
  lưới tham số làm hình học vận hành danh nghĩa. Đây là giả định của phép biến đổi.
* ColdNominalGeometry áp dụng biến dạng nhiệt theo cụm quanh tâm dọc trục từng
  bề mặt và độ tăng bán kính ly tâm của hai rotor từ mô hình kết cấu. Dữ liệu
  ngoài miền nhiệt độ của vật liệu chỉ cho phép ước lượng trong bản nháp.
* ManufacturingGeometry cộng lượng dư trên các vùng lưới đại diện cho mặt chuẩn,
  mặt lắp, shroud và spigot. Bù biến dạng dùng mô hình thu gọn với cổng hiệu chuẩn
  cantilever và CalculiX. Các vùng này chưa có độ chi tiết của BRep gia công.
  Cần đánh giá độc lập mặt chuẩn, gá đặt và trường chuyển vị trước khi dùng thực tế.
* measure_as_built nhận bán kính CMM theo mã chi tiết, ba khe hở lắp nguội theo
  mét và hai tần số theo Hz. Các phần chưa đo giữ kích thước danh nghĩa.
  Kết quả chứa sai số modal và phép tính lại khe hở nóng cùng các chuỗi C1–C5.

Mã băm liên kết từng lưới với phiên bản trước và physics_sha256. BOM ghi riêng
state_sha256 và catalog_sha256. Hình bao cặp ổ lăn trong CAD chỉ là tham chiếu.
Mã mua lấy từ catalog hiện hành với số lượng hai ổ. Mỗi chi tiết MAKE có một
STL ở mỗi thư mục cold và manufacturing. Khối lượng là kg trên một đơn vị.
Khi nhà cung cấp chưa có khối lượng, phần còn lại của ngân sách COTS được chia đều
theo số đơn vị thiếu dữ liệu và gắn estimated. Chỉ dùng phân bổ này để lập dự toán.
Các mã REF vẫn cần được xác nhận với nhà cung cấp.

## Rà soát trước phát hành

1. Dùng cùng một CatalogRepository cho sizing, MDA, CAE V2 và rà soát chế tạo.
   Có thể truyền catalog_repository vào StudioController. Catalog mặc định thiếu
   dữ liệu theo quy trình và creep cần thiết để phát hành.
2. Xuất Job Bundle V2, nhập báo cáo đúng job, xác nhận đủ bảy cổng. Sau khi đổi
   vật lý, giải lại MDA và gửi job mới. Cung cấp dữ liệu HIL, coupon Build Plate #0,
   hiệu chuẩn và kiểm tra bench cho MRR trước khi ký Design Freeze.
3. Chọn **Review Build File...**. JSON từ công cụ trích xuất độc lập phải có
   geometry_sha256 của lưới chế tạo, build_file_sha256, gcode_runtime_write_locked
   và extracted_build_params chứa đủ BUILD_KEYS trong inspection_plan.py.
   UI đối chiếu SHA-256 file thực tế trước khi ghi nhận người duyệt. API
   record_build_review nhận báo cáo đã được kiểm tra ở đầu vào. Phần mềm không
   tự phân tích mã máy hay kiểm tra khóa ghi trên phần cứng.
4. Chọn **Draft Manufacturing Package...** để xem các mục chặn. Manifest, hồ sơ
   và tiêu đề STL mang nhãn DRAFT_NOT_FOR_MANUFACTURING. Dùng **Manufacturing
   Release Package...** để rà soát lại và phát hành vào thư mục trống.
   ReleaseBlockedError.blockers liệt kê các điều kiện chưa đạt.
5. Lưu riêng ReleasePackage.manifest_sha256. Gọi verify() để kiểm tra manifest
   và từng tệp. Engineering Dossier kèm bản vẽ SVG/PNG khi có QApplication.

## Phạm vi xác minh

Hai suite mới kiểm tra giao thức phần mềm. Bài 14 bước dùng nhiệm vụ 300 N
ở điểm định cỡ lạnh, catalog thử tách riêng, kết quả kiểm tra sơ bộ giả lập cho
MDO và báo cáo CAE, HIL, MRR, LPBF tổng hợp. Không có phép đo trên phần cứng,
không có chạy solver 3D bên ngoài hay thử nóng động cơ. Kết quả kiểm thử
không chứng nhận vật liệu, quy trình in hoặc thiết kế để chế tạo thực tế.

### Kết quả kiểm thử ngày 14/12/2026

Mỗi module được chạy trong subprocess riêng bằng
`C:\Users\PC\scoop\apps\python\3.11.5\python.exe -m unittest`.

| Phép kiểm | Kết quả |
| --- | --- |
| 32 suite Sprint 6 | 279/279 |
| test_manufacturing_geometry_gdt_and_bom | 9/9 |
| test_guided_workflow_and_end_to_end_release | 7/7 |
| Tổng | 34/34 suite, 295/295 bài |
| RSS test_ui_m2 và khởi động lạnh | 135,7 MB và 111,0 MB |
| Fast MDA JE-180 và ca 300 N trong bài 14 bước | 0,259 s và 0,650 s |
| Khớp manifest mặc định và manifest gồm toàn bộ papers | 133/133 và 254/254 |

Mã SHA-256 tổng hợp của manifest mặc định là
`9c863b339d2c990f0bf2d414c352b458f68e420a62d5dc66f02a35e94dcdbd1d`.
Mã của manifest mở rộng là
`40b0c1c98b7185da64274dc2d4348716d6ea6b1508a77b9df552dd46f20ede85`.
Cả hai dùng JSON với sort_keys=True và mã hóa UTF-8.
