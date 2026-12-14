# Nghiên cứu Toàn diện: Động cơ Turbojet 1 Trục Cỡ Nhỏ (Small / Micro / Expendable Single-Shaft Turbojet)

> **Phạm vi nghiên cứu:** Động cơ phản lực luồng đơn 1 trục (*single-shaft / single-spool turbojet*), dải lực đẩy ~400–1.500 N (~90–340 lbf), đường kính thân ~150–280 mm — tiêu biểu như **Pratt & Whitney TJ150**, **Kratos TDI-J85**, **PBS TJ80-120 / TJ100**, **Beehive Industries Frenzy 6 / 8**, và các dòng micro-turbojet kinh điển (KJ66, Teledyne J402, Microturbo TRI-60).
>
> **Thư viện cục bộ đã tải:** 45 tệp PDF (235,55 MB) đã kiểm tra toàn vẹn tại [papers/CATALOG.md](../papers/CATALOG.md).

---

## 1. Bản chất vật lý & Đặc thù của Turbojet 1 trục cỡ nhỏ

Khác với động cơ phản lực cỡ lớn (nhiều tầng hướng trục, 2–3 trục đồng tâm, làm mát cánh phức tạp), khi thu nhỏ đường kính động cơ xuống ~150–280 mm, các **quy luật tỷ lệ (*scaling laws*)** làm thay đổi hoàn toàn bài toán thiết kế:

1. **Hiệu ứng số Reynolds thấp (*Low-Reynolds-Number Effects*):** Lớp biên dày tương đối so với chiều cao cánh, làm tăng tổn thất ma sát và tách dòng trong máy nén & tuốc-bin → hiệu suất đẳng entropy giảm từ ~88–90% (động cơ lớn) xuống còn **~72–82%** (máy nén ly tâm/hỗn hợp cỡ nhỏ) và **~78–86%** (tuốc-bin cỡ nhỏ).
2. **Độ nhạy khe hở đỉnh cánh (*Tip Clearance Sensitivity*):** Sai số gia công cơ khí và giãn nở nhiệt không thể thu nhỏ tỷ lệ thuận với kích thước động cơ. Khe hở 0,3–0,5 mm trên cánh cao 8–15 mm chiếm tỷ lệ lớn hơn rất nhiều so với động cơ cỡ lớn → gây tổn thất rò khí đỉnh cánh mạnh.
3. **Truyền nhiệt liên hợp không đoạn nhiệt (*Non-Adiabatic / Conjugate Heat Transfer*):** Do tỷ số diện tích bề mặt trên thể tích lớn và khoảng cách giữa buồng đốt/tuốc-bin tới máy nén rất ngắn, nhiệt dẫn ngược từ vùng nóng sang máy nén làm nóng dòng khí nén, giảm hiệu suất chu trình thực tế (xem Verstraete et al., DOI `10.1115/1.2720874` và `10.1016/j.apenergy.2014.10.075`).
4. **Tốc độ quay siêu cao (40.000 – 120.000+ RPM):** Để giữ vận tốc vòng đỉnh cánh máy nén $U_2 \approx 450\text{–}550\text{ m/s}$ (nhằm đạt tỷ số áp suất $PR \approx 3{,}5\text{–}6{,}5$ chỉ trong 1 tầng), đường kính nhỏ buộc số vòng quay tăng vọt → đặt gánh nặng cực lớn lên ổ bi ($DN$ cao), cân bằng động rotor và ứng suất ly tâm đĩa tuốc-bin.
5. **Bất khả kháng về làm mát cánh (*Uncooled Turbine*):** Cánh tuốc-bin quá mỏng/nhỏ khó tạo kênh làm mát nội bộ bằng đúc thông thường → nhiệt độ đầu vào tuốc-bin ($TIT / T_{t4}$) bị giới hạn bởi vật liệu (~1.050–1.250 K cho vận hành dài hạn, hoặc có thể đẩy cao hơn nếu là động cơ tuổi thọ ngắn *limited-life*).

---

## 2. Phân tích chuyên sâu theo 8 khía cạnh kỹ thuật

### Khía cạnh 1 — Nền tảng, Chu trình nhiệt động & Định cỡ tổng thể (0D/1D Cycle & Sizing)
- **Mục tiêu:** Xác định lưu lượng khí $\dot{m}$, tỷ số áp suất máy nén $PR$, nhiệt độ trước tuốc-bin $T_{t4}$, điểm làm việc (*operating line*), lực đẩy riêng (*specific thrust*), suất tiêu hao nhiên liệu (*TSFC*) và hiệu suất trên toàn dải độ cao/Mach (0 – 12 km, Mach 0 – 0,9).
- **Thông số điển hình phân khúc 100–270 lbf:**
  - $PR$: 3,5 – 5,5 (một tầng ly tâm/hỗn hợp)
  - $T_{t4}$: 1.050 – 1.250 K (EGT đầu ra ~650 – 870 °C)
  - TSFC tĩnh mực nước biển: ~1,10 – 1,35 lb/(lbf·h) (~0,112 – 0,138 kg/(N·h))
  - Tỷ số lực đẩy/trọng lượng khô (*T/W*): ~6 : 1 đến 9,5 : 1 (PBS TJ80-120 đạt ~9,4 : 1).
- **Tài liệu cốt lõi nên đọc trước:**
  - Đã tải: `01_fundamentals_overview_cycle/2025_Micro_Gas_Turbine_Evolution_Quarter_Century_Review.pdf`, `2026_Golla_Design_and_Manufacturing_Small_Turbojet_Engine.pdf`, `2026_Aksoy_Performance_Modelling_Micro_Turbojet_Flight_Conditions.pdf`.
  - Tải thủ công: Benini & Giacometti (`10.1016/j.apenergy.2007.05.006`), Epstein (`10.1115/1.1739245`), Verstraete & Bowkett (`10.1016/j.apenergy.2014.10.075`), giáo trình Mattingly / Walsh & Fletcher / NATO `RTO-EN-AVT-131`.

### Khía cạnh 2 — Máy nén Ly tâm & Dòng hỗn hợp + Bộ khuếch tán (Compressor & Diffuser)
- **Lựa chọn kiến trúc:**
  - **Máy nén ly tâm (*Centrifugal / Radial*):** Phổ biến nhất (PBS TJ100, Kratos TDI, KJ66). 1 tầng đạt $PR \approx 3{,}5\text{–}5{,}5$, cánh chắc chắn, dễ phay CNC 5 trục từ phôi nhôm 7075-T6 / 2618 hoặc hợp kim Titan Ti-6Al-4V (khi $PR > 4{,}5$ và nhiệt độ ra cao). Dùng cánh chia (*splitter blades*) và góc uốn ngược (*backsweep* 25°–40°) để mở rộng biên chống surge (*surge margin*).
  - **Máy nén dòng hỗn hợp (*Mixed-Flow / Diagonal*):** Dùng trên **Pratt & Whitney TJ150** và các thiết kế tối ưu diện tích mặt cắt ngang nhỏ nhất (*high thrust per frontal area*). Lưu lượng đi qua trên cùng đường kính ngoài lớn hơn ly tâm thuần, giảm góc ngoặt dòng khí 90° sang buồng đốt.
  - **Bộ khuếch tán (*Diffuser*):** Gồm khoang không cánh (*vaneless space*) + khuếch tán cánh (*wedge / airfoil / pipe diffuser*) + cánh nắn dòng hướng trục (*deswirler / crossover diffuser*) để đưa khí ổn định vào buồng đốt.
- **Tài liệu cốt lõi đã tải (`02_compressor_diffuser/`):**
  - Cơ bản/1D meanline: NASA Galvas `TN-D-6729` (1972) & `TN-D-7487` (1973) — công thức định cỡ theo tốc độ riêng $N_s$ và mô hình tổn thất off-design kinh điển.
  - Chuyên sâu/Hiện đại: NASA/UTRC `CR-2014-218114/REV1` (332 trang, máy nén ly tâm hiệu suất cao), `vanEck (2023, 2025)` (máy nén dòng hỗn hợp + crossover diffuser), `Bhavsar (2024)` (pipe diffuser), `OJFD (2019)` (hiệu ứng khe hở đỉnh cánh).

### Khía cạnh 3 — Buồng đốt & Hệ thống phun nhiên liệu tối giản (Combustor & Fuel System)
- **Kiến trúc buồng đốt:** Hầu hết dùng **buồng đốt hình khuyên (*annular*)** — có thể là dòng thẳng (*straight-through*) hoặc **dòng ngược (*reverse-flow annular*, như P&W TJ150)** giúp rút ngắn chiều dài trục (tăng tần số cộng hưởng uốn trục!).
- **3 công nghệ phun nhiên liệu phổ biến & mức độ đơn giản hóa:**
  1. **Ống bay hơi (*Vaporizer / Evaporator Sticks*):** Phổ biến trên KJ66 và nhiều micro-turbojet giá rẻ. Nhiên liệu đi vào ống thép chịu nhiệt đặt ngược dòng trong vùng lửa, hóa hơi trước khi trộn khí → **chỉ cần bơm nhiên liệu áp suất thấp (vài bar)**, không cần kim phun lỗ siêu nhỏ dễ tắc, chịu được nhiên liệu bẩn/đa nhiên liệu (*Jet-A, JP-8, Diesel*).
  2. **Đĩa văng ly tâm (*Rotary Slinger Combustor*):** Kinh điển trên họ Williams, Turbomeca, Teledyne J69/J402. Nhiên liệu đi dọc trục rỗng và được văng ly tâm qua các lỗ khoan trên trục quay ở 40.000+ RPM → **nguyên tử hóa cực tốt bằng lực ly tâm, hoàn toàn bỏ vòi phun cao áp và ống góp phân phối nhiên liệu (fuel manifold)** → cắt giảm mạnh linh kiện & chi phí!
  3. **Vòi phun đơn giản (*Simplex / Airblast / Spray Ring*):** Như trên NASA TM-X-2857 hoặc P&W TJ150 (spray ring + đánh lửa độ cao tin cậy).
- **Tài liệu cốt lõi:**
  - Đã tải (`03_combustor_fuel_injection/`): `NASA TM-X-2857` (buồng đốt hình khuyên chi phí thấp bằng tôn đục lỗ), `NASA CR-168334` (ảnh hưởng tính chất nhiên liệu), `Zenodo 2643907` (tính toán lỗ phân phối khí buồng đốt micro-turbojet), `JGPP 2024` (swirler in 3D), `Dopieralski 2025` (đa nhiên liệu).
  - Tải thủ công (rất quan trọng!): Choi et al. về slinger combustor (`10.1007/s12206-007-1106-6`, `10.1007/s12206-009-1206-6`), Dubey (`10.1115/1.4050916`), Waitz (`10.1115/1.2819633`), Zhou & Zhu về ống bay hơi (`10.3390/app16083764`, `10.1016/j.applthermaleng.2025.128571`), AM combustor (`10.1016/j.enconman.2021.114805`).

### Khía cạnh 4 — Tuốc-bin Hướng trục vs Hướng tâm & Vật liệu Vùng nóng (Turbine & Hot Section)
- **So sánh 2 lựa chọn tuốc-bin 1 tầng không làm mát:**
  - **Tuốc-bin hướng trục (*Single-Stage Axial Turbine* — như PBS TJ80/TJ100, KJ66):** Đường kính mặt cắt nhỏ với lưu lượng lớn, quán tính quay thấp (tăng tốc nhanh), dòng thoát thẳng ra vòi phụt. Nhược điểm: chiều cao cánh ngắn nên rất nhạy khe hở đỉnh và tổn thất thứ cấp; cánh mỏng dễ cộng hưởng rung.
  - **Tuốc-bin hướng tâm (*Single-Stage Radial-Inflow Turbine* — như P&W TJ150, bản chế từ turbocharger):** Chịu tỷ số giãn nở 1 tầng lớn rất tốt, kết cấu đĩa cánh dày dặn cực bền với dị vật/gia tốc phóng, ít nhạy khe hở đỉnh ở cỡ siêu nhỏ, dễ đúc nguyên khối (*investment casting*) hoặc in 3D/phay blisk. Nhược điểm: quán tính quay lớn hơn, ứng suất ly tâm tại chân đĩa cao, khối lượng lớn hơn một chút ở lực đẩy >1.000 N.
- **Vật liệu & Triết lý tuổi thọ ngắn (*Limited-Life Design*):**
  - Hợp kim chuẩn: **Inconel 713C** (đúc mẫu chảy — cực phổ biến cho rotor tuốc-bin micro-jet), **MAR-M247** (chịu nhiệt cao hơn ~50–80 °C), **Inconel 718** (rất dễ in 3D LPBF, chịu nhiệt thấp hơn 713C/MAR-M247 nhưng phù hợp buồng đốt, stator, vỏ hoặc rotor tuổi thọ ngắn), **Haynes 282 / CM247LC**.
  - **Đòn bẩy Limited-Life:** Với động cơ thương mại (tuổi thọ 10.000+ giờ), giới hạn nhiệt bị khống chế bởi biến dạng rão (*creep*) dài hạn. Với động cơ tiêu hao/UAV (tuổi thọ thiết kế **1 – 25 giờ**), theo đường cong **Larson-Miller Parameter (LMP)**, cùng một vật liệu cho phép chịu ứng suất cao hơn hoặc nhiệt độ $T_{t4}$ cao hơn đáng kể mà **không cần làm mát cánh hay phủ gốm TBC đắt tiền**.
- **Tài liệu cốt lõi đã tải (`04_turbine_hot_section_materials/`):**
  - `NASA-SP-290 Vol 1–3` (Glassman, 392 trang — giáo trình kinh điển về cả tuốc-bin hướng trục lẫn hướng tâm).
  - `NASA-CR-195454` (Glassman — bộ phương trình 1D thiết kế tuốc-bin hướng tâm RTD).
  - `NASA-TN-D-7625` (tuốc-bin hướng trục 1 tầng cho turbojet chi phí thấp).
  - `JZUS 2015` (tối ưu tích hợp khí động-kết cấu tuốc-bin hướng tâm MGT).

### Khía cạnh 5 — Động lực học trục, Ổ đỡ & Bôi trơn (Rotordynamics, Bearings & Lubrication)
- **Kết cấu trục 1 trục:** Thường dùng bố trí 2 ổ đỡ đặt trong vùng lạnh (giữa máy nén và buồng đốt, dạng *overhung* — tuốc-bin treo công-xôn ở đầu nóng, máy nén treo công-xôn ở đầu lạnh) hoặc đặt 1 ổ trước máy nén + 1 ổ giữa. Thiết kế phải tính toán biểu đồ Campbell (*Campbell diagram*) để vận hành trên hay dưới tốc độ tới hạn uốn (*critical speeds*) an toàn và tránh rung tự kích (*subsynchronous whirl*).
- **3 phương án ổ đỡ & bôi trơn giúp đơn giản hóa tối đa:**
  1. **Ổ bi tiếp xúc góc lai gốm (*Hybrid Ceramic Angular-Contact Bearings* — bi $\text{Si}_3\text{N}_4$, vòng thép) + Bôi trơn trộn dầu trong nhiên liệu (*Total-Loss Fuel-Oil Lubrication*):** Dùng trên PBS TJ80/TJ100 và gần như toàn bộ micro-turbojet hiện nay. Pha ~2–5% dầu tuốc-bin tổng hợp trực tiếp vào nhiên liệu (hoặc trích 1 nhánh rất nhỏ ~1–3% lưu lượng nhiên liệu làm mát/bôi trơn ổ bi rồi đốt luôn) → **loại bỏ hoàn toàn thùng dầu, bơm hút hồi dầu (*scavenge pump*), két làm mát dầu và phớt cơ khí phức tạp!**
  2. **Ổ bi gốm bôi trơn bằng chính nhiên liệu phản lực (*Fuel-Lubricated*) hoặc mỡ chịu nhiệt nạp sẵn (*Grease-Packed Sealed Bearings*):** Phù hợp tuyệt đối cho động cơ dùng 1 lần (*expendable*) hoạt động < 1–3 giờ (giảm thêm đường ống và phụ kiện).
  3. **Ổ đệm khí lá (*Gas Foil Bearings — Journal & Thrust*):** Không dầu 100%, chịu nhiệt cực cao, tốc độ quay vô hạn theo giới hạn DN (xem NASA DellaCorte `TM-209782`, `GT2008-50377`). Nhược điểm: khả năng chịu tải va đập/G-load khi phóng tên lửa kém hơn ổ bi lăn và cần lớp phủ ma sát rắn khi khởi động/dừng.
- **Tài liệu cốt lõi đã tải (`05_rotordynamics_bearings_lubrication/`):**
  - `NASA TM-100288` (Zaretsky — ổ bi gốm cho tuốc-bin khí), `NASA TM-209782` & `GT2008-50377` (DellaCorte — ổ đệm khí lá), `NASA TM-2000-210059` (báo cáo tổng hợp tribology), `Tribology Online 2025` (review ổ chặn khí lá).

### Khía cạnh 6 — Điều khiển FADEC, Khởi động & Chẩn đoán (Control, Starting & Embedded Power)
- **Tích hợp điện tử thay cơ khí:** Thay vì bộ điều khiển thủy-cơ (*Hydromechanical FCU*) hàng trăm chi tiết, động cơ nhỏ hiện đại dùng **vi điều khiển FADEC + bơm bánh răng điện BLDC điều tốc PWM** để định lượng nhiên liệu chính xác theo vòng kín RPM và giới hạn EGT/gia tốc chống surge.
- **Khởi động & Phát điện không cần hộp số (*Gearless*):**
  - Gắn **máy phát-khởi động nam châm vĩnh cửu không chổi than (BLDC / PMG)** trực tiếp trên đầu mũi trục máy nén (PBS TJ80/100 tạo 650–2.300 W; Kratos TDI-J85 tạo 1,5 kW; P&W TJ150 tạo 2,0 kW) → vừa đề máy trên mặt đất, vừa cấp điện cho tải chiến thuật/điều khiển UAV mà **không cần hộp số phụ kiện (accessory gearbox)**.
  - **Khởi động trên không (*Air-Launch*):** Kết hợp **gió tạt quay trục (*windmilling start*)** hoặc **ống mồi thuốc nổ rắn (*pyrotechnic cartridge impingement start*)** — giúp khởi động dưới 5–7 giây sau khi thả khỏi máy bay mang.
- **Tài liệu cốt lõi đã tải (`06_fadec_control_starting_diagnostics/`):**
  - `Derbel 2025` (`#031`, tham số điều khiển lực đẩy cận âm) và bộ 4 báo cáo NASA về mô phỏng động lực học & điều khiển số turbojet (`#027–#030`: `19720009072`, `19720023127`, `19740013282`, `20110011381`). *(Cảnh báo đã xác minh trong `bang-chung.md`: tệp `#032` `METU_Electronic_Control_Unit_Design_...pdf` bị lệch nội dung sang luận văn Giảng dạy tiếng Anh — đã cách ly `REF` và **tuyệt đối không sử dụng**.)*
  - Tải thủ công cực hay: Xia (`10.1016/j.cja.2013.06.003` — khởi động gió tạt windmilling), Andoga (`10.3390/machines7010003`, `10.1155/2018/8328792`), bơm nhiên liệu điện (`10.3390/aerospace9100607`).

### Khía cạnh 7 — Cửa hút khí, Vòi phụt & Tích hợp thân bay (Inlet, Nozzle & Integration)
- **Cửa hút khí (*Inlet / S-Duct*):** Trên tên lửa/UAV thân ẩn, động cơ thường đặt bên trong thân dùng ống hút cong hình chữ S (*S-duct*). Thiết kế cần tránh tách dòng tạo méo áp suất (*inlet distortion*) gây surge máy nén 1 tầng.
- **Vòi phụt (*Nozzle*):** Đa số dùng **vòi phụt hội tụ cố định (*fixed convergent nozzle*)** — không cơ cấu cánh biến thiên để tối giản tuyệt đối. Tuy nhiên, có thể lắp thêm **vòi phụt kiểu ống phóng (*ejector nozzle*)** hoặc **vòi răng cưa (*chevron*)** để hút thêm khí mát xung quanh giúp giảm tín hiệu hồng ngoại (IR signature), giảm ồn và tăng nhẹ lực đẩy tĩnh (~5–15%) mà không thêm chi tiết chuyển động.
- **Tài liệu cốt lõi đã tải (`07_inlet_nozzle_integration/`):**
  - `NASA 19930002889` & `19940017118` (2 báo cáo kinh điển nhất của NASA về dòng chảy trong ống hút S-duct khuếch tán), `CEAS 2021` (vòi phụt ejector cho turbojet rất nhỏ), `NASA 19830018568` & `19930093782` (hiệu suất vòi phụt & phương pháp đo lực đẩy).

---

## 3. Xu hướng hiện đại: Đơn giản hóa chi tiết, Tăng sản lượng & Đánh đổi kỹ thuật

Đây chính là trọng tâm chuyển dịch lớn nhất của ngành động cơ phản lực cỡ nhỏ giai đoạn 2020–2026 (được gọi là kỷ nguyên **"Affordable Mass"** / **Attritable Propulsion**):

### 3.1. Bài toán Đánh đổi cốt lõi (Trade-off Matrix)

| Tiêu chí | Turbofan cỡ nhỏ truyền thống (VD: Williams F107) | Turbojet 1 trục tối giản hiện đại (VD: Beehive Frenzy, P&W TJ150 AM, Kratos TDI-J85, PBS TJ80) |
| :--- | :--- | :--- |
| **Số trục & cấu trúc** | 2 trục đồng tâm (LP fan + HP core) | **1 trục duy nhất**, 1 tầng nén + 1 tầng tuốc-bin |
| **Số lượng chi tiết** | 500 – 1.500+ chi tiết | **~40 – 150 chi tiết** (in 3D rút xuống ~40 chi tiết / ~15 cụm) |
| **TSFC (Hao nhiên liệu)** | Thấp (~0,68 – 0,85 lb/lbf·h) | **Cao hơn ~30–50%** (~1,15 – 1,35 lb/lbf·h) — *chấp nhận đánh đổi!* |
| **Đơn giá sản xuất hàng loạt** | Rất cao (vài trăm nghìn USD/chiếc) | **Thấp hơn 5x – 10x** (mục tiêu hàng chục nghìn USD khi sản lượng cao) |
| **Thời gian sản xuất / chuỗi cung ứng** | Phụ thuộc đúc rèn truyền thống (lead time 12–18 tháng) | **Chuỗi cung ứng số (LPBF + đúc liền khối + CNC)**, lead time tính bằng tuần |
| **Tuổi thọ thiết kế** | Dài hạn / bảo dưỡng định kỳ | **Ngắn hạn / tiêu hao (1 – 25 giờ)**, không cần đại tu |

### 3.2. 7 Đòn bẩy kỹ thuật giúp giảm tối đa số chi tiết mà vẫn giữ lực đẩy

1. **Tích hợp cụm chi tiết bằng In 3D kim loại (DfAM — Part Consolidation / Unitization):**
   - Dùng công nghệ thiêu kết laser chọn lọc bột kim loại (**LPBF / SLM / DMLS**): gộp vỏ ngoài (*outer casing*), bộ khuếch tán (*diffuser*), ống dẫn nhiên liệu, buồng đốt (*combustor liner*) và vành cánh hướng dòng tĩnh tuốc-bin (*NGV — Nozzle Guide Vane*) thành **1–3 khối in nguyên vẹn**, loại bỏ hàng trăm bu-lông, mặt bích, gioăng làm kín và công đoạn hàn thủ công.
   - *Minh chứng thực tế:* **Beehive Industries Frenzy** rút từ ~400–600 chi tiết xuống còn **~40 chi tiết**; **Pratt & Whitney GATORWORKS** hợp nhất >50 chi tiết vùng nóng của **TJ150** và thử nghiệm cấu hình **~60% thể tích động cơ được in 3D** (kể cả bánh công tác tuốc-bin); **Palman & Cukurel (2025, `10.1115/1.4069915`)** trình diễn phương pháp in micro gas turbine không cần cấu trúc đỡ (*support-free pre-assembled*).
2. **Đúc liền khối (*Integrally Cast Rotors / Stators*) & Phay Blisk nguyên khối:**
   - Thay vì lắp từng lá cánh riêng lẻ bằng rãnh đuôi én (*fir-tree root*) vào đĩa tuốc-bin (đòi hỏi gia công chuốt cực đắt), đúc mẫu chảy nguyên khối bánh tuốc-bin (*integral wheel*, kinh nghiệm thực chiến từ `NASA TM-X-71782` 1975) hoặc phay CNC 5 trục nguyên khối bánh máy nén (*impeller*).
3. **Bỏ toàn bộ hệ thống dầu bôi trơn tuần hoàn:**
   - Dùng **bôi trơn tổn thất toàn phần trộn nhiên liệu (*fuel-oil mix*, 2–5% dầu)** hoặc **bôi trơn trực tiếp bằng nhiên liệu / ổ bi kín nạp mỡ** cho nhiệm vụ ngắn → bỏ thùng dầu, bơm dầu, bơm hồi, bộ lọc dầu, két làm mát dầu.
4. **Phun nhiên liệu áp suất thấp (Vaporizer) hoặc ly tâm tích hợp trục (Slinger):**
   - Bỏ hoàn toàn bơm nhiên liệu áp suất cao (40–70 bar) và giàn kim phun tinh vi. Bơm bánh răng điện nhỏ gọn (vài bar) + ECU điều tốc PWM là đủ.
5. **Bỏ hộp số phụ kiện (*Accessory Gearbox*):**
   - Tích hợp **BLDC / PMG Starter-Generator** đồng trục ngay mũi động cơ; mọi phụ tải (bơm nhiên liệu, đánh lửa) chạy điện từ ắc-quy / máy phát.
6. **Chấp nhận hao nhiên liệu hơn một chút để đơn giản hóa khí động & vật liệu:**
   - Không dùng bộ hồi nhiệt (*recuperator* — nặng, đắt, tăng tiết diện và khó làm kín), không dùng tầng máy nén thứ hai hay tầng quạt bypass, không làm mát nội bộ cánh tuốc-bin (*uncooled*). Với tầm bay vài trăm km ở tốc độ Mach 0,7–0,85, khối lượng nhiên liệu tăng thêm 15–25% vẫn rẻ hơn và gọn hơn nhiều so với độ phức tạp của turbofan 2 trục.
7. **Tối ưu theo tuổi thọ ngắn (*Limited-Life Structural & Material Margin*):**
   - Thiết kế cho nhiệm vụ 1–25 giờ thay vì 10.000 giờ giúp giảm chi phí kiểm định không phá hủy (NDT), cho phép biên độ rão (*creep*) cao hơn, hoặc thậm chí dùng vật liệu sẵn có hơn (ví dụ thép không gỉ chịu nhiệt ở các vùng tải thấp / Inconel 718 thay hợp kim đơn tinh thể cực đắt).

---

## 4. Lộ trình đọc tài liệu đề xuất (Từ cơ bản → Chuyên sâu)

| Giai đoạn | Mục tiêu | Tài liệu bắt đầu (có sẵn trong `papers/` hoặc sách chuẩn) |
| :--- | :--- | :--- |
| **Tuần 1–2: Nền tảng** | Hiểu nguyên lý chu trình Brayton, quy luật thu nhỏ (*scaling*), cấu tạo tổng thể turbojet 1 trục | 1. `01_.../2025_Micro_Gas_Turbine_Evolution_Quarter_Century_Review.pdf`<br>2. `01_.../2026_Golla_Design_and_Manufacturing_Small_Turbojet_Engine.pdf`<br>3. Sách *Model Jet Engines* (Kamps) + *Elements of Propulsion* (Mattingly) + NATO `RTO-EN-AVT-131` |
| **Tuần 3–4: Triết lý giá rẻ & Xu hướng AM** | Nắm vững thiết kế tối giản linh kiện, đánh đổi TSFC vs sản lượng, DfAM | 1. `08_.../1976_NASA_TM_X_3392_...Part1_Design_Fabrication.pdf` & `Part2`<br>2. `08_.../1975_NASA_TM_X_71782_Integrally_Cast_Components...pdf`<br>3. `08_.../2026_Boretti_Metal_Additive_Manufacturing_UAV...pdf`<br>4. DOI thủ công: `10.1115/1.4069915` & `10.1016/j.eng.2017.05.017` |
| **Tuần 5–6: Máy nén & Khuếch tán** | Tính 1D meanline, chọn $N_s$, đường đặc tính surge/choke, chọn ly tâm vs hỗn hợp | 1. `02_.../1972_NASA_TN_D_6729_Galvas...pdf` & `1973_NASA_TN_D_7487...pdf`<br>2. `02_.../2023_vanEck_Impeller_Tip_Clearance...pdf` & `2024_Bhavsar_Pipe_Diffuser...pdf`<br>3. Tham khảo sâu: `02_.../2017_NASA_CR_2014_218114_REV1...pdf` (332 trang) |
| **Tuần 7–8: Buồng đốt & Tuốc-bin** | Thiết kế lỗ khí buồng đốt, vaporizer/slinger; chọn tuốc-bin hướng trục vs hướng tâm & ứng suất nhiệt | 1. `03_.../1973_NASA_TM_X_2857_Annular_Combustor...pdf` & `2019_Design_Analysis_Annular...pdf`<br>2. `04_.../1994_NASA_SP_290_Glassman_Turbine_Design...pdf` & `1995_NASA_CR_195454...pdf`<br>3. `04_.../1974_NASA_TN_D_7625_Turbine_Low_Cost_Turbojet...pdf`<br>4. DOI thủ công: `10.1007/s12206-007-1106-6` (slinger), `10.3390/app16083764` (vaporizer) |
| **Tuần 9–10: Cơ khí trục, Ổ bi, FADEC & Tích hợp** | Động lực học trục tốc độ cao, bôi trơn, điều khiển khởi động/chống surge, S-duct & vòi phụt | 1. `05_.../1988_NASA_TM_100288_Zaretsky_Ceramic_Bearings...pdf` & `2000_NASA_TM_209782_DellaCorte...pdf`<br>2. `06_.../1972_NASA_19720009072_...pdf`, `1972_NASA_19720023127_...pdf`, `2025_Derbel_...pdf` *(bỏ qua `#032` bị lệch nguồn; nạp bổ sung Andoga/Xia)*<br>3. `07_.../1992_NASA_19930002889_...S-duct.pdf` & `2021_CEAS_...Ejector_Nozzles...pdf` |

---

## 5. Phần mềm & Công cụ mô phỏng khuyên dùng (cho dự án nghiên cứu/thiết kế)

- **Tính chu trình 0D & điểm làm việc:** **GasTurb** (chuẩn công nghiệp), **NASA NPSS**, hoặc mã nguồn mở Python **OpenMDAO / pyCycle** (`github.com/OpenMDAO/pyCycle`) & **Cantera** (hóa học cháy).
- **Thiết kế 1D/3D cánh máy nén & tuốc-bin:** **AxSTREAM / Concepts NREC** (thương mại), **ANSYS BladeGen + Vista CCD/RTD**, hoặc mã nguồn mở **ParaBlade** / **T-AXI** / **TurboGrid**.
- **CFD & Truyền nhiệt liên hợp (CHT):** **ANSYS CFX / Fluent**, **STAR-CCM+**, hoặc mã nguồn mở **OpenFOAM** / **SU2** (rất mạnh cho turbomachinery).
- **FEA ứng suất ly tâm, rão, rung (Campbell) & Rotordynamics:** **ANSYS Mechanical**, **ROSS (Rotordynamic Open Source Software — Python)** (`github.com/petrobras/ross`), **CalculiX**.

---

## 6. Danh mục đầy đủ tài liệu (Đã tải & DOI tải thủ công)

Xem danh sách chi tiết toàn bộ **45 tệp PDF đã tải cục bộ**, **22 bài báo Open Access cần tải bằng trình duyệt**, **35 bài báo học thuật trả phí kèm DOI đã xác thực 100%**, và **12 sách giáo trình / tài liệu hãng** tại:
- [papers/CATALOG.md](../papers/CATALOG.md)
