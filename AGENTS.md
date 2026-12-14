# Kho nghiên cứu `jet_engine` (Động cơ Turbojet 1 Trục Cỡ Nhỏ, In 3D Kim loại & AI/LLM)

Hai cụm lệnh bên dưới là yêu cầu bằng ngôn ngữ tự nhiên (không phải lệnh shell) để vận hành kho tài liệu theo nguyên tắc **Local-First, xác minh trên PDF gốc, không bịa số liệu**.

---

## Tra kho: `<câu hỏi kỹ thuật>`

1. **Khoanh vùng theo nhóm chuyên ngành trước (Topic Router):**  
   Mở bảng **Tra nhanh theo nhóm** trong `papers/_research_index/bang-chung.md` (12 nhóm chuyên đề `01`–`12` + `REF`) để gom sẵn tập `#ID` ứng viên ở cả cột `Primary` và `Secondary`.
2. **Truy hồi toàn văn cục bộ theo từng trang (SQLite FTS5):**  
   Chạy lệnh tìm kiếm trên chỉ mục toàn văn `papers/_research_index/fulltext.sqlite` với từ khóa chuyên ngành và từ đồng nghĩa tiếng Anh:
   ```powershell
   python -X utf8 papers/_research_index/tra_cuu.py --query '<FTS5 query>' --limit 15
   ```
   *(Có thể lọc theo nhóm bằng `--cat 02` hoặc 1 bài cụ thể bằng `--id 005`. Nếu sau này có kết nối NotebookLM, có thể hỏi bổ sung NotebookLM ở bước này nhưng chỉ xem là phễu tìm nguồn, **không phải đáp án kỹ thuật cuối cùng**.)*
3. **Tra bảng bằng chứng & xác minh trực tiếp trên PDF gốc:**  
   Đối chiếu `#ID`, đầu ra đã chứng minh và giới hạn trong `papers/_research_index/bang-chung.md` (lưu ý: **`#032`** bị lệch nội dung hoàn toàn sang ngành Giảng dạy tiếng Anh — không được sử dụng làm bằng chứng kỹ thuật). Với mọi công thức, thông số, đơn vị hoặc phương án thiết kế:
   - Mở trực tiếp trang PDF đã xác thực `SHA-256`:
     ```powershell
     python -X utf8 papers/_research_index/tra_cuu.py --page <ID> <page_num>
     ```
   - Nếu gặp **bảng số phức tạp, đồ thị *compressor map*, biểu đồ Campbell, bộ slide (`#009`, `#084`) hoặc báo cáo scan NASA thập niên 1970 có lỗi OCR**, bắt buộc **render ảnh PNG** để đọc trực tiếp bằng thị giác:
     ```powershell
     python -X utf8 papers/_research_index/tra_cuu.py --render <ID> <page_num> --dpi 180
     ```
   - Nếu `SHA-256` báo `MISMATCH`, coi mốc trang cũ hết hiệu lực cho đến khi đối chiếu lại bản mới.
4. **Tách ranh giới bằng chứng rõ ràng:**  
   - Với câu hỏi đa phân hệ (vd: *Máy nén ly tâm + In 3D LPBF + Giới hạn nứt*), tách từng vế gắn với `#ID` và số trang riêng.
   - Tách biệt **tác giả đã chứng minh** khỏi **tổng hợp/đề xuất áp dụng cho động cơ `jet_engine`**.
   - **Tuyệt đối không đánh đồng:** tính `0D/1D` hay `CFD/FEA` với thử nghiệm vật lý; không đánh đồng `AI / SURROGATE BENCHMARK` với đo thực nghiệm; không đánh đồng `RIG TEST` (khí lạnh / cold-air / single-track LPBF) với `ENGINE HOT-FIRE` (chạy nổ thật nguyên cụm động cơ); không ngoại suy số liệu thép 316L hoặc GE J85 cỡ lớn sang Inconel/micro-turbojet mà không ghi rõ ranh giới.
5. **Khuôn trả lời chuẩn:**  
   **Kết luận → Bằng chứng (`#ID`, tên bài, trang PDF, hình/bảng) → Mức kiểm chứng & Giới hạn / Điều kiện thử**. Nếu hai nguồn cho kết quả khác nhau, nêu rõ điều kiện từng bài; nếu kho không có căn cứ, nói thẳng **"chưa đủ bằng chứng trong kho"**. Không dùng file kiểm thử thay PDF gốc.

---

## Cập nhật kho

Đây là quy trình **tăng dần (incremental), chỉ-đọc ở bước kiểm kê**. Không tự di chuyển/đổi tên/xóa PDF, không tự cấp ID mới khi chưa được Brand duyệt.

1. **Thả tài liệu mới:** Chép toàn bộ PDF mới vào `papers/00_inbox/` (hoặc thư mục con tương ứng).
2. **Chạy kiểm kê chỉ-đọc:**
   ```powershell
   python -X utf8 papers/_research_index/kiem_ke.py
   ```
   - Kiểm tra các mục: `inbox_new`, `inbox_duplicates_of_indexed`, `new_outside_inbox`, `changed`, `renamed`, `missing`, `duplicate_content`, `next_id`.
   - Nếu phát hiện file trùng `SHA-256` với `#ID` đã có, báo Brand quyết định — **tuyệt đối không tự xóa file**.
3. **Rà soát X-quang Vòng 1 trên các file mới & chờ duyệt:**  
   Đọc 4 vùng trọng yếu (*Title/Abstract/TOC, Methodology/Setup, Results, Conclusion/Limitations*) của riêng các file mới, đề xuất thư mục đích (`01`–`12`), nhóm `Primary/Secondary`, `Mức kiểm chứng` để Brand duyệt.
4. **Cập nhật nối tiếp sau khi được duyệt:**
   - **Giữ nguyên 100% `#ID` cũ** (không đánh lại số); file mới gán nối tiếp từ `next_id` (`085`, `086`, ...).
   - Di chuyển từ `00_inbox/` sang thư mục đích.
   - Nối dòng mới vào `papers/_research_index/ra-soat.md` và `papers/_research_index/bang-chung.md` (Topic Router + Bảng bằng chứng + Bảng `SHA-256`).
   - Cập nhật chỉ mục toàn văn tăng dần:
     ```powershell
     python -X utf8 papers/_research_index/tra_cuu.py --update
     ```
   - Chạy lại `python -X utf8 papers/_research_index/kiem_ke.py` xác nhận **0 sai lệch**, và kiểm tra nhanh 1 câu hỏi có bằng chứng + 1 đối chứng âm.
