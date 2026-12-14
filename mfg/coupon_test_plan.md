# Kế hoạch Hiệu chuẩn Mẫu thử Coupon LPBF Inconel 718 & Cổng QA Trước khi In Cụm Động cơ (`JE-180`)

> **Hạng mục:** Phase 6 — Step 6.2 (`mfg/coupon_test_plan.md`)  
> **Cơ sở tham số:** [`mfg/lpbf_process_window.json`](lpbf_process_window.json) · [`mfg/process_plan_lpbf_cnc.json`](process_plan_lpbf_cnc.json) · [`mfg/gdt_stackup_report.json`](gdt_stackup_report.json)  
> **Mức kiểm chứng hiện tại:** **KẾ HOẠCH HIỆU CHUẨN VẬT LÝ BẮT BUỘC** — Tuyệt đối **KHÔNG** in nguyên khối `M1 / M2 / M3` trước khi hoàn tất và đạt chuẩn toàn bộ bàn in coupon hiệu chuẩn trên chính máy in LPBF mục tiêu!

---

## 1. Mục tiêu & Ranh giới Bằng chứng từ Kho 118 PDF

1. **Khung cửa sổ khởi đầu đã chứng minh cho Inconel 718:**
   - Mật độ năng lượng thể tích $VED = \frac{P}{v \cdot h \cdot t} \in [60; 120]\text{ J/mm}^3$ ở chiều dày lớp bột $t \in [30; 40]\ \mu\text{m}$ giúp giảm thiểu pha Laves giòn và đạt mật độ tương đối **$> 99,5\%$** ([`#045`](../papers/08_expendable_lowcost_additive_trends/2026_Boretti_Metal_Additive_Manufacturing_UAV_Gas_Turbine_Propulsion_Review.pdf) tr. 11, *TỔNG QUAN*).
   - Tổng hợp 89 nghiên cứu ML tối ưu quy trình–cấu trúc–cơ tính LPBF (có IN718, [`#117`](../papers/11_ai_llm_am_process_quality/2023_Liu_Review_ML_Process_Performance_Optimization_LPBF.pdf) tr. 8, 23–24, *TỔNG QUAN*) chỉ rõ: **cửa sổ tham số và mô hình ML dễ quá khớp mẫu nhỏ và không tự chuyển giao giữa các máy LPBF khác nhau** — bắt buộc hiệu chuẩn lại Build Plate #0 trên chính máy in mục tiêu.
   - Bài học luyện kim sống còn trên 63 mẫu IN718 ([`#100`](../papers/04_turbine_hot_section_materials/2022_Dong_Process_Optimization_SEBM_Inconel_718.pdf) tr. 10, 13, *RIG TEST* — **lưu ý quy trình SEBM ≠ LPBF**): **đạt mật độ $> 99,5\%$ và cùng mức $VED$ vẫn KHÔNG đủ bảo đảm độ dẻo** — sự xuất hiện của pha Laves/$\delta$ và bột chưa chảy làm độ giãn dài tụt mạnh từ `34,0%` xuống `7,6%`. Do đó bắt buộc phải soi tổ chức tế vi (SEM/OM) và kéo cơ tính nóng bên cạnh đo mật độ.
   - Bộ thông số nhiệt-vật lý chuẩn đối chứng cho **IN718** ($\rho = 8.190\text{ kg/m}^3, c_p = 435\text{ J/(kg·K)}, k = 11,2\text{ W/(m·K)}, T_m = 1.673\text{ K}$) và **IN738LC** ($\rho = 8.110, c_p = 558,3, k = 19,8, T_m = 1.543\text{ K}$) có sẵn trong cơ sở dữ liệu thực nghiệm `MeltpoolNet` ([`#081`](../papers/11_ai_llm_am_process_quality/E02_2022_MeltpoolNet_ML_Metal_AM_MeltPool_Prediction_arXiv2201.11662.pdf) tr. 36, Table A.10, *AI BENCH + THỰC NGHIỆM*).
   - Tiêu chuẩn hình học tránh khuyết tật bể nóng chảy ([`#073`](../papers/11_ai_llm_am_process_quality/C01_2026_AgentAM_AI_Agent_Spatter_Defect_LPBF_Optimization_arXiv2611.05171.pdf) tr. 6):
     - Tránh *Keyhole porosity*: $D/W \le 1,25$ (ngưỡng gốc Scime & Beuth cho IN718; vùng tối ưu $0,60 \le D/W \le 1,05$).
     - Tránh *Lack-of-Fusion (LoF)*: $D/t \ge 1,5$ (tối thiểu nghiêm ngặt $D/t > 1,0$, chồng lấp giữa các đường quét $\ge 25\%$).
     - Tránh *Balling* (đứt đoạn Plateau–Rayleigh): $L/W \le 2,35$.
2. **Ranh giới Cấm Ngoại suy (Strict Non-Extrapolation Guardrails):**
   - **Cấm** lấy thẳng mô hình đa thức $(P, v)$ của `AgentAM` ([`#073`](../papers/11_ai_llm_am_process_quality/C01_2026_AgentAM_AI_Agent_Spatter_Defect_LPBF_Optimization_arXiv2611.05171.pdf) tr. 6, 26) vì mô hình đó huấn luyện trên thép **SS316L** ở lớp bột dày **`137 µm`**.
   - **Cấm** lấy thẳng hệ số hiệu chuẩn `PPB-DT` ([`#082`](../papers/11_ai_llm_am_process_quality/E03_2023_Physics_Based_ML_Digital_Twin_LPBF_arXiv2311.07821.pdf) tr. 6, 32) vì bộ đó hiệu chuẩn cho **IN625**.
   - **Cấm** lấy thẳng tham số quy trình (dòng tia, tốc độ quét, lớp `50 µm`, gia nhiệt bàn `900 °C` trong chân không) hoặc cơ tính kéo *as-built* nhiệt độ phòng của **SEBM** ([`#100`](../papers/04_turbine_hot_section_materials/2022_Dong_Process_Optimization_SEBM_Inconel_718.pdf) tr. 1, 3, 10) áp sang **LPBF** (khí trơ, bàn `100–150 °C`, lớp `30–40 µm`).
   - **Cấm** dùng quy trình kiểm file in `LLM-ADAM` ([`#079`](../papers/11_ai_llm_am_process_quality/C07_2026_LLM_ADAM_Agent_PrePrint_Anomaly_Detection_AM_arXiv2605.03328.pdf) tr. 6) hay kiến trúc điều khiển thời gian thực `LLM-3D Print` ([`#118`](../papers/11_ai_llm_am_process_quality/2025_Jadhav_CMU_LLM_3D_Print_Monitor_Control.pdf) tr. 1, 6, 13) nguyên bản trên nhựa **MEX/FDM** cho máy LPBF kim loại — chỉ kế thừa kiến trúc 3 tầng `Extractor → Deterministic Diff → Judge` kèm nguyên tắc **khóa cứng ghi đè G-code / lệnh tắt máy** sau khi nạp bộ luật kim loại LPBF IN718 của `JE-180`.

---

## 2. Ma trận Bàn in Hiệu chuẩn (Build Plate #0 — IN718 Qualification DOE)

In **1 bàn in chuẩn** trên đúng máy in LPBF (laser sợi quang 400 W, khí trơ Argon/Nitơ $O_2 < 100\text{ ppm}$, gia nhiệt đế $100\text{–}150^\circ\text{C}$, lớp bột $t = 40\ \mu\text{m}$, chiến lược xoay $67^\circ$, dải quét 5 mm):

### 2.1. Ma trận DOE 9 khối lập phương mật độ ($12 \times 12 \times 12\text{ mm}$)

| Mã mẫu | Công suất $P$ [W] | Tốc độ $v$ [mm/s] | Khoảng quét $h$ [µm] | Lớp $t$ [µm] | $VED$ [J/mm³] | Mục tiêu kiểm tra |
|---|---:|---:|---:|---:|---:|---|
| `C-01` | 240 | 1.100 | 100 | 40 | 54,5 | Biên dưới kiểm tra ngưỡng bắt đầu LoF |
| `C-02` | 240 | 960 | 100 | 40 | 62,5 | Cận dưới dải tối ưu `#045` |
| `C-03` | 260 | 1.000 | 100 | 40 | 65,0 | Vùng mật độ cao, ít ứng suất dư |
| `C-04` | 285 | 960 | 100 | 40 | **74,2** | **Điểm tâm chuẩn đề xuất (Nominal Center)** |
| `C-05` | 285 | 960 | 90 | 40 | 82,5 | Tăng chồng lấp rãnh quét |
| `C-06` | 300 | 900 | 100 | 40 | 83,3 | Năng suất cao |
| `C-07` | 300 | 850 | 90 | 40 | 98,0 | Cận trên dải tối ưu `#045` |
| `C-08` | 300 | 750 | 90 | 40 | 111,1 | Kiểm tra pha Laves & biến dạng nhiệt |
| `C-09` | 320 | 700 | 90 | 40 | 127,0 | Biên trên kiểm tra ngưỡng bắt đầu Keyhole |

### 2.2. Các mẫu chứng thực hình học & cơ tính đi kèm (in cùng thông số `C-04`)
1. **Mẫu kéo tiêu chuẩn nhiệt độ phòng ASTM E8 (6 thanh: 3 phương `XY`, 3 phương `Z`) + Mẫu kéo nhiệt độ cao ASTM E21 tại `650 °C` (4 thanh: 2 phương `XY`, 2 phương `Z`):** đánh giá dị hướng cơ tính nguội và nóng sau **Stress Relief `1065 °C / 1,5 h` + HIP `1160 °C / 100 MPa / 4 h` + AMS 5664 Solution & Double Age (`718 °C / 621 °C`)** — bắt buộc bổ sung kéo nóng `650 °C` để khắc phục giới hạn đo nhiệt độ phòng của `#100`.
2. **Mẫu thành mỏng & góc treo (*Thin-Wall & Overhang Artifact*):** vách dày `0,8 / 1,0 / 1,5 / 2,0 mm` (khớp thành liner `1,0 mm` và vỏ áp lực `2,0–2,4 mm` trong Step 3.2) và các mặt nghiêng `40° / 45° / 50°` (khớp mái vòm buồng đốt `49,5°` và vách `M1/M3 >= 46°`), kèm mẫu rãnh cách nhiệt stator `2,0–2,5 mm` cho khớp `M1–M2` ([`#087`](../papers/01_fundamentals_overview_cycle/2007_Verstraete_Numerical_Study_Heat_Transfer_Micro_Gas_Turbines.pdf) tr. 6).
3. **Mẫu ống hóa hơi lòng trơn & cánh NGV cắt lát (*Plain Vaporizer & 3-Vane NGV Sector*):**
   - 2 ống vaporizer **lòng trơn 100%** `ID 7,0 mm / wall 1,0 mm` (**tuyệt đối không nhồi lattice/tổ ong** theo `#097` tr. 11–12 & `#098` tr. 5; không dùng kích thước mâu thuẫn của `#099`) kiểm chứng khả năng **rung thoát bột 100%** không tắc nghẽn.
   - 1 cụm 3 cánh NGV nguyên khối kiểm chứng **sai lệch chiều rộng cổ $o_{\text{ngv}}$ sau in** (xác thực độ lớn lượng dư AFM/CNC cần thiết để khóa diện tích cổ $A_4 = 29,59\text{ cm}^2 \pm 1,5\%$ theo `#018` tr. 3) và độ nhám bề mặt $R_a$ thực tế cho bước cập nhật độ nhám CFD Step 4.1–4.3!
4. **Thanh đo ứng suất dư kiểu Cầu (*Cantilever Distortion Artifact*):** cắt wire-EDM một đầu để đo độ cong đàn hồi thực → hiệu chuẩn trực tiếp tensor **Inherent Strain** cho mô phỏng biến dạng `CalculiX` ở Step 6.2!

---

## 3. Tiêu chí Nghiệm thu Bắt buộc (Pass / Fail Gate cho Coupon)

| Hạng mục kiểm định | Phương pháp đo | Tiêu chí ĐẠT (Pass) | Hành động nếu TRƯỢT |
|---|---|---|---|
| **Mật độ tương đối** | Archimedes + kim tương quang học 3 mặt cắt (hoặc Micro-CT) | **$> 99,5\%$** ([`#045`](../papers/08_expendable_lowcost_additive_trends/2026_Boretti_Metal_Additive_Manufacturing_UAV_Gas_Turbine_Propulsion_Review.pdf) tr. 11), lỗ rỗng đơn lẻ $< 100\ \mu\text{m}$ *(điều kiện CẦN, chưa ĐỦ — xem dòng vi cấu trúc bên dưới)* | Dịch $(P,v,h)$ về trung tâm vùng không LoF / không Keyhole |
| **Vi cấu trúc sau HIP + AMS 5664 (Bắt buộc độc lập `#100`)** | Kính hiển vi quang học / SEM ăn mòn trên cả mặt cắt `XY` & `Z` | **0 nứt nhiệt**, **0 chuỗi pha Laves / pha $\delta$ liên tục ở biên hạt**, **0 cụm bột chưa chảy (*LoF*)** (chặn rủi ro tụt độ giãn dài `34,0%→7,6%` dù cùng VED như [`#100`](../papers/04_turbine_hot_section_materials/2022_Dong_Process_Optimization_SEBM_Inconel_718.pdf) tr. 10, 13) | Kéo dài thời gian đồng hóa HIP / tăng nhiệt dung dịch `1065 °C` & siết lại $(P, v, h)$ |
| **Cơ tính kéo nguội (XY & Z)** | ASTM E8 ở nhiệt độ phòng | $YS \ge 965\text{ MPa}$, $UTS \ge 1.150\text{ MPa}$, độ giãn dài $\ge 12\%$, chênh lệch XY–Z $< 10\%$ | Kiểm tra chất lượng bột/khí bảo vệ & chu trình hóa già kép |
| **Cơ tính kéo nóng `650 °C` (XY & Z)** | ASTM E21 tại `650 °C` (vùng nhiệt trần vỏ/NGV tĩnh IN718) | $YS_{650^\circ\text{C}} \ge 780\text{ MPa}$, $UTS_{650^\circ\text{C}} \ge 920\text{ MPa}$, độ giãn dài $\ge 10\%$, không đứt giòn biên hạt pha $\delta$ | Chỉnh chu trình giải hòa/hóa già AMS 5664 hoặc hạ công suất quét giảm thiên tích Nb |
| **Hình học thành mỏng & overhang** | CMM / quét quang học 3D | Sai lệch thành `1,0 mm` trong $\pm 0,12\text{ mm}$; bề mặt góc $45^\circ$ không sụp xỉ; khe cách nhiệt `M1–M2` $\ge 2,0\text{ mm}$ thông thoáng (`#087` tr. 6) | Tinh chỉnh thông số *downskin contour* (giảm công suất biên dưới) |
| **Thoát bột & Độ nhám kênh kín** | Borescope + chụp X-quang + đo $R_a$ | **0 bột kẹt** trong 12 ống vaporizer lòng trơn; $R_a \le 10\ \mu\text{m}$ *as-printed* và $\le 3,2\ \mu\text{m}$ sau AFM | Áp dụng đánh bóng dòng mài mòn (AFM) cho cổ NGV & diffuser |
| **Biến dạng thanh Cantilever** | Đo chiều cao cong sau cắt wire-EDM | Biến dạng suy ra cho khối `M1/M2/M3` **$< 50\%$ lượng dư CNC** (`0,6–1,5 mm`) | Hiệu chuẩn lại mô hình *Inherent Strain* và xuất file CAD bù biến dạng ngược (*pre-distortion*) |
| **Thử đốt buồng đốt khí quyển hở (`M2`)** | Bệ thử khí quyển hở chạy Jet-A thật trước khi lắp động cơ ([`#108`](../papers/08_expendable_lowcost_additive_trends/1987_Jones_AIAA_87_2140_GEMJET_Small_LowCost_Expendable_Turbojet.pdf) tr. 12) | Đánh lửa lặp lại ổn định ở `15% N` tương đương, không đóng cặn trong ống bay hơi, phân bố nhiệt chu vi đồng đều (`PF <= 0,30`) | Tinh chỉnh vị trí bugi mồi / lưu lượng gió sơ cấp trước khi lắp rotor chạy nổ thật |

---

## 4. Lưu ý mở rộng cho Rotor Tuốc-bin (Nếu chọn nhánh In 3D ABD-900AM / IN738LC)

- **Tuyệt đối không in rotor tuốc-bin bằng IN718** (bị khóa cấm từ Gate `G0` vì $T_{\text{metal}} \approx 863^\circ\text{C} > 650\text{–}700^\circ\text{C}$).
- Nhánh ưu tiên hiện tại của `JE-180` là **đúc mẫu chảy chân không nguyên khối IN713C hoặc MAR-M247 + HIP** (`#038` tr. 6) kết hợp **cổ trục đặc (*solid-cob stub-shaft*)** đã kiểm chứng Burst `1,43–1,51` ở Step 4.4 sơ bộ.
- Nếu sau này chuyển sang nhánh in 3D rotor bằng **ABD-900AM** hoặc **IN738LC**, bắt buộc lặp lại đúng quy trình Build Plate #0 riêng cho hợp kim đó + bổ sung thử nghiệm **rão nóng (*stress-rupture*) ở `850–900 °C` tại `250–300 MPa` (đạt $\ge 25\text{ h}$)** trước khi cấp phép chạy nổ!
