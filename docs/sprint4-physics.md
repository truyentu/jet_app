# Sprint 4 — Mô hình sơ bộ cho BLANK_SHEET

## Đọc kết quả

Sau khi chạy Fast MDA, đọc `secondary_air_summary`, `thermal_summary`, `catalog_summary`, `catalog_sha256` và `throughflow_summary` trong `final_state.auxiliary_context`. Các kết quả đều ở mức `preliminary`. Trạng thái hội tụ số và tính khả thi của linh kiện được báo riêng. Khi có `NO_FEASIBLE_COMPONENT`, xem `missing` và `rejection_reasons`. Các kích thước còn trong state lúc đó chỉ dùng để chẩn đoán.

Để lấy các mặt cắt cho bước hình học, dùng API sau trên trạng thái đã giải.

```python
from turbojet_studio.solvers.throughflow import solve_engine_throughflow

flow = solve_engine_throughflow(result.final_state, graph, n_span=7, vortex="free")
if not flow.valid_for_cad:
    raise ValueError(flow.blocking_reasons)
rows = flow.impeller, flow.diffuser, flow.ngv, flow.rotor
```

Mỗi hàng chứa các tiết diện bất biến, sắp từ hub tới shroud. Hàng diffuser rỗng khi không có vane. Các trạm hướng kính dùng vành khăn tương đương giữ diện tích thông dòng. Hai cụm dùng gốc z cục bộ riêng. Vận tốc xoáy tuân theo lũy thừa của bán kính với số mũ −1 hoặc −0,85. Tích phân hình thang theo bán kính cho lưu lượng và công Euler. Sai số năng lượng đo độ khớp công Euler với công trục 1D. Mach trung bình dùng để ước tính trạng thái tĩnh. Mô hình bỏ qua độ cong đường dòng, incidence và deviation. Phản lực âm là chỉ báo rủi ro tách dòng. Cần CFD hoặc thử nghiệm để xác nhận tách dòng. Cờ CAD chỉ cho phép chuyển sang bước tạo hình sơ bộ.

## Khí thứ cấp và nhiệt

Mạng giải đồng thời áp suất và nhiệt độ tại ba nút bằng Newton có giảm bước. Dấu của lưu lượng theo chiều tên nhánh, enthalpy lấy từ phía thượng lưu. Chu trình chỉ trừ tổng lưu lượng có dấu qua back_feed, bearing_feed và purge_feed. Mô hình không hoàn lưu bleed vào nozzle. Công ma sát đã trừ trong eta_m được đưa vào mạng nhiệt như nguồn nhiệt. Dòng phân nhánh sử dụng cp không đổi. Các hệ số tiết diện, xoáy khoang, truyền nhiệt và nhiệt dung kim loại cần hiệu chuẩn. Tính dội nhiệt bằng Euler ẩn trong 900 giây sau khi dừng cấp khí, sương và nguồn ma sát.

`FastMDAPipeline(graph, network_options={"hot_gap_m": gap})` cho phép khảo sát khe hở nóng theo mét. Khi bỏ qua tùy chọn này, họ seal lấy khe hở theo tỷ lệ với khe nóng hiện hành. Có thể thay toàn bộ catalog qua `catalog_repository` của pipeline hoặc PreliminarySizingEngine. Dùng cùng snapshot khi mở lại dự án. Hash lưu trong state giúp phát hiện thay đổi nhưng không chứa bản sao dữ liệu tùy biến.

## Nguồn và giới hạn

- Cân bằng bán kính tham chiếu #019, Glassman, *Turbine Design and Application*, trang PDF 93. Công thức carryover dùng [Texas A&M TRC-SEAL-01-19, trang 16, phương trình 5–6](https://rotorlab.tamu.edu/TRIBGROUP/Pubs_An_Seals_files/TRC-SEAL-01-19%20Laby%20Seal%20Carry-Over%20Coef%20REPORT.pdf#page=16) trong mô hình Martin/Egli.
- Kích thước, khối lượng, tải và tốc độ danh mục ổ hybrid theo [SKF 10112/6 EN, trang 34–38](https://cdn.skfmediahub.skf.com/api/public/0901d19680277795/pdf_preview_medium/SuPB_ACBB_High_speed_E_design_10112_6_EN_pdf_preview_medium.pdf#page=36) và [GMN HY S 619/6](https://www.gmn.de/en/ball-bearings/sizes/619-6/). Giới hạn tốc độ theo điều kiện bôi trơn của hãng. Dải preload dùng giả định sàng lọc. Tuổi thọ ISO 281 dùng hệ số 1, không cộng thưởng tuổi thọ gốm theo lưu ý #022, Zaretsky, trang PDF 5.
- Mã có REF là nhóm yêu cầu sơ bộ cho foil, seal, bơm, van và máy điện. Chưa xác nhận mã đặt hàng, tải thực hoặc chế độ nhiệt của các nhóm này. Ổ foil không dùng tuổi thọ L10 hay tải tĩnh của ổ lăn.
- Cơ tính IN718 rèn theo [Special Metals, bảng 22](https://www.specialmetals.com/documents/technical-bulletins/inconel/inconel-alloy-718.pdf#page=11), nội suy tuyến tính giữa nhiệt độ phòng và 1200 °F. E, alpha và k dùng giá trị tham chiếu khối từ bảng 4 và 5, khác điều kiện xử lý mẫu kéo. IN718 LPBF HIP dùng dữ liệu hướng 0° và 90° ở nhiệt độ phòng theo [Kasperovich và cộng sự, bảng S1](https://elib.dlr.de/212193/1/Kas25_M%26D_Tailoring%20the%20strength%20of%20IN718%2BSupplementaryMaterials.pdf#page=28). IN713C đúc dùng điểm tham chiếu đĩa của solver 1D. Thuộc tính thiếu trả về None. Không ngoại suy nhiệt độ hoặc tự sinh đường mỏi và creep.
