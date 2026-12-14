# Rà soát kho PDF `jet_engine` – bản phân loại vòng rộng (118 tài liệu)

118 tài liệu / 3.867 trang (ngày rà: 07/12/2026; giữ nguyên `#001–#084`, bổ sung nối tiếp `#085–#118`). Mỗi dòng là nhận định vòng rộng dựa trên đọc trực tiếp trang đầu, mục phương pháp, kết quả và kết luận của PDF gốc; không phải nguyên văn. Chỉ số trang tính từ 1. Không suy diễn “chưa xác minh” thành “không tồn tại”.

**Bộ phân loại 12 chủ đề + `REF`:** `01` Cycle, Scaling Laws & Engine Overview; `02` Centrifugal & Mixed-Flow Compressor / Diffuser; `03` Combustor, Vaporizer, Slinger & Fuel System; `04` Axial/Radial Turbine, Uncooled Hot Section & Superalloys; `05` Rotordynamics, Bearings & Oil-Free / Fuel-Oil Lubrication; `06` FADEC, Control, Starting & Windmilling; `07` Inlet, S-Duct, Exhaust Nozzle & Thrust Measurement; `08` Low-Cost, Expendable Design, Part Consolidation & Metal AM; `09` AI / ML / Diffusion / PINNs for Aerodynamics & Performance; `10` LLM & Multi-Agent Automation for CAD, CFD & MDO; `11` AI & LLM for Metal AM / LPBF Process, Defects & Yield; `12` OEM Datasheets, Certifications & Reference Engines; `REF` Out-of-Domain / Cross-Domain Reference (or Mismatched File). Nhóm đứng trước dấu `/` là nhóm chính (`Primary`), nhóm sau là nhóm phụ (`Secondary`).

> **Cảnh báo rà soát quan trọng:** `#032` (`METU_Electronic_Control_Unit_Design_Miniature_Jet_Engine_Thesis.pdf`) **bị lệch nội dung hoàn toàn** (thực tế là luận văn Thạc sĩ Giảng dạy tiếng Anh của Oktay Aslan, 2009 — xếp vào `REF`, không dùng làm bằng chứng kỹ thuật). `#009` và `#084` là bộ slide trình bày NASA (nhiều đồ thị, nên dùng `tra_cuu.py --render` khi trích số liệu). Các báo cáo scan thập niên 1970–1980 (`#005, #006, #013, #018, #027, #028, #029, #033, #038, #039, #040, #106, #107, #108` — lưu ý `#108` tr. 7 không có chữ OCR) và các tệp dùng font Symbol (`#085, #093, #098` bị OCR/text đọc nhầm ký hiệu `µm` thành `mm` hoặc `m P`) bắt buộc render ảnh PNG khi chốt số liệu/đơn vị thiết kế. Tách rạch ròi ranh giới công nghệ ở `#100` (**SEBM ≠ LPBF** trên Inconel 718) và `#118` (**MEX/FDM nhựa ≠ LPBF kim loại**); cảnh báo **mâu thuẫn nội tại hình học/thử nghiệm** ở `#099` (không trích thẳng kích thước thiết kế nếu chưa kiểm chứng độc lập).

### 001. 2025_Micro_Gas_Turbine_Evolution_Quarter_Century_Review.pdf
- [Mở PDF – trang 1](../01_fundamentals_overview_cycle/2025_Micro_Gas_Turbine_Evolution_Quarter_Century_Review.pdf#page=1) · Đường dẫn: `01_fundamentals_overview_cycle/2025_Micro_Gas_Turbine_Evolution_Quarter_Century_Review.pdf`
- Nhóm phân loại: `01/08` · Mức kiểm chứng: `TỔNG QUAN`. Tổng quan 25 năm tiến hóa động cơ micro gas turbine từ Kurt Schreckling FD3-64, KJ66 tới các dòng hiện đại (tỷ số lực đẩy/trọng lượng, quy luật tỷ lệ hình học, xu hướng chế tạo).
- Điểm đọc vòng rộng: PDF tr. 1, 2. Tổng: 8 trang (TB 4011.8 ký tự/trang).

### 002. 2026_Aksoy_Performance_Modelling_Micro_Turbojet_Flight_Conditions.pdf
- [Mở PDF – trang 1](../01_fundamentals_overview_cycle/2026_Aksoy_Performance_Modelling_Micro_Turbojet_Flight_Conditions.pdf#page=1) · Đường dẫn: `01_fundamentals_overview_cycle/2026_Aksoy_Performance_Modelling_Micro_Turbojet_Flight_Conditions.pdf`
- Nhóm phân loại: `01` · Mức kiểm chứng: `0D/1D / GIẢI TÍCH + MÔ PHỎNG`. Mô hình nhiệt động học dự đoán lực đẩy, TSFC và hiệu suất của micro-turbojet theo biến thiên độ cao bay và số Mach; nhấn mạnh micro-engine không chỉ là bản thu nhỏ tuyến tính của động cơ lớn.
- Điểm đọc vòng rộng: PDF tr. 1, 3, 13. Tổng: 14 trang (TB 3727.4 ký tự/trang).

### 003. 2026_Golla_Design_and_Manufacturing_Small_Turbojet_Engine.pdf
- [Mở PDF – trang 1](../01_fundamentals_overview_cycle/2026_Golla_Design_and_Manufacturing_Small_Turbojet_Engine.pdf#page=1) · Đường dẫn: `01_fundamentals_overview_cycle/2026_Golla_Design_and_Manufacturing_Small_Turbojet_Engine.pdf`
- Nhóm phân loại: `01/08` · Mức kiểm chứng: `0D/1D / GIẢI TÍCH + CFD/FEA`. Báo cáo đồ án thiết kế tổng thể một turbojet mô hình nhỏ theo trường phái Kamps (KJ66): tính chu trình Brayton, CAD, CFD, phân tích kết cấu và in 3D mẫu.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 15. Tổng: 15 trang (TB 1510.8 ký tự/trang).

### 004. 2026_Kilic_Performance_Searching_Micro_Turbojet_Optimization.pdf
- [Mở PDF – trang 2](../01_fundamentals_overview_cycle/2026_Kilic_Performance_Searching_Micro_Turbojet_Optimization.pdf#page=2) · Đường dẫn: `01_fundamentals_overview_cycle/2026_Kilic_Performance_Searching_Micro_Turbojet_Optimization.pdf`
- Nhóm phân loại: `01/09` · Mức kiểm chứng: `ENGINE HOT-FIRE + MÔ PHỎNG`. Đo thực nghiệm hiệu suất và exergy trên động cơ micro-turbojet thật JetCat P80, sau đó chạy tối ưu đa mục tiêu (MOGA, MOGWO, MOPSO) để tìm chế độ vận hành tối ưu.
- Điểm đọc vòng rộng: PDF tr. 2, 4, 14. Tổng: 15 trang (TB 3367.3 ký tự/trang).

### 005. 1972_NASA_TN_D_6729_Galvas_Centrifugal_Compressor_Specific_Speed.pdf
- [Mở PDF – trang 1](../02_compressor_diffuser/1972_NASA_TN_D_6729_Galvas_Centrifugal_Compressor_Specific_Speed.pdf#page=1) · Đường dẫn: `02_compressor_diffuser/1972_NASA_TN_D_6729_Galvas_Centrifugal_Compressor_Specific_Speed.pdf`
- Nhóm phân loại: `02` · Mức kiểm chứng: `0D/1D / GIẢI TÍCH`. Báo cáo kinh điển NASA Lewis (Galvas 1972): tương quan giải tích giữa hình học thiết kế máy nén ly tâm và hiệu suất cực đại theo tốc độ riêng (specific speed Ns).
- Điểm đọc vòng rộng: PDF tr. 1, 13, 22. Tổng: 42 trang (TB 1074.4 ký tự/trang).

### 006. 1973_NASA_TN_D_7487_Galvas_Off_Design_Centrifugal_Compressor.pdf
- [Mở PDF – trang 1](../02_compressor_diffuser/1973_NASA_TN_D_7487_Galvas_Off_Design_Centrifugal_Compressor.pdf#page=1) · Đường dẫn: `02_compressor_diffuser/1973_NASA_TN_D_7487_Galvas_Off_Design_Centrifugal_Compressor.pdf`
- Nhóm phân loại: `02` · Mức kiểm chứng: `0D/1D / GIẢI TÍCH`. Chương trình FORTRAN kinh điển của NASA (Galvas 1973) dự đoán đường đặc tính off-design (compressor map, surge/choke, mô hình tổn thất từng phần) cho máy nén ly tâm.
- Điểm đọc vòng rộng: PDF tr. 1, 7, 14. Tổng: 62 trang (TB 1072.8 ký tự/trang).

### 007. 2017_NASA_CR_2014_218114_REV1_High_Efficiency_Centrifugal_Compressor.pdf
- [Mở PDF – trang 1](../02_compressor_diffuser/2017_NASA_CR_2014_218114_REV1_High_Efficiency_Centrifugal_Compressor.pdf#page=1) · Đường dẫn: `02_compressor_diffuser/2017_NASA_CR_2014_218114_REV1_High_Efficiency_Centrifugal_Compressor.pdf`
- Nhóm phân loại: `02` · Mức kiểm chứng: `CFD/FEA + RIG TEST`. Báo cáo chuyên khảo 332 trang của NASA/UTRC về máy nén ly tâm hiệu suất cao cỡ nhỏ (HECC): thiết kế khí động 3D, chế tạo, cân bằng động và kiểm chứng bệ thử toàn diện.
- Điểm đọc vòng rộng: PDF tr. 1, 10, 22. Tổng: 332 trang (TB 1785.4 ký tự/trang).

### 008. 2019_OJFD_Centrifugal_Compressor_Scaling_Tip_Clearance.pdf
- [Mở PDF – trang 1](../02_compressor_diffuser/2019_OJFD_Centrifugal_Compressor_Scaling_Tip_Clearance.pdf#page=1) · Đường dẫn: `02_compressor_diffuser/2019_OJFD_Centrifugal_Compressor_Scaling_Tip_Clearance.pdf`
- Nhóm phân loại: `02/01` · Mức kiểm chứng: `CFD/FEA`. Nghiên cứu CFD về hiệu ứng thu nhỏ kích thước (scaling) và khe hở đỉnh cánh (tip clearance) đối với hiệu suất và tỷ số áp suất máy nén ly tâm cho micro gas turbine.
- Điểm đọc vòng rộng: PDF tr. 1, 3, 12. Tổng: 14 trang (TB 2134.9 ký tự/trang).

### 009. 2023_NASA_GT2023_103128_HECC_Vaneless_Diffuser_Transition_Duct.pdf
- [Mở PDF – trang 1](../02_compressor_diffuser/2023_NASA_GT2023_103128_HECC_Vaneless_Diffuser_Transition_Duct.pdf#page=1) · Đường dẫn: `02_compressor_diffuser/2023_NASA_GT2023_103128_HECC_Vaneless_Diffuser_Transition_Duct.pdf`
- Nhóm phân loại: `02` · Mức kiểm chứng: `RIG TEST`. Bộ 42 slide trình bày ASME Turbo Expo 2023 của NASA Glenn (mật độ chữ thấp 105 ký tự/trang, chủ yếu hình/đồ thị): nâng cấp bệ thử máy nén nhỏ HECC cho cấu hình vaneless diffuser & ống chuyển tiếp. *(LƯU Ý: mật độ chữ thấp / slide — ưu tiên render ảnh PNG khi đọc đồ thị)*
- Điểm đọc vòng rộng: PDF tr. 1, 37, 42. Tổng: 42 trang (TB 105.3 ký tự/trang).

### 010. 2023_vanEck_Impeller_Tip_Clearance_MGT_Mixed_Flow_Compressor.pdf
- [Mở PDF – trang 1](../02_compressor_diffuser/2023_vanEck_Impeller_Tip_Clearance_MGT_Mixed_Flow_Compressor.pdf#page=1) · Đường dẫn: `02_compressor_diffuser/2023_vanEck_Impeller_Tip_Clearance_MGT_Mixed_Flow_Compressor.pdf`
- Nhóm phân loại: `02` · Mức kiểm chứng: `CFD/FEA + RIG TEST`. Nghiên cứu của nhóm Stellenbosch (van Eck, van der Spuy, Gannon) về ảnh hưởng khe hở đỉnh cánh trên máy nén dòng hỗn hợp (mixed-flow) gắn bộ khuếch tán crossover cho MGT.
- Điểm đọc vòng rộng: PDF tr. 1, 1. Tổng: 13 trang (TB 3172.3 ký tự/trang).

### 011. 2024_Bhavsar_Pipe_Diffuser_Centrifugal_Compressor_Micro_GT_arXiv.pdf
- [Mở PDF – trang 1](../02_compressor_diffuser/2024_Bhavsar_Pipe_Diffuser_Centrifugal_Compressor_Micro_GT_arXiv.pdf#page=1) · Đường dẫn: `02_compressor_diffuser/2024_Bhavsar_Pipe_Diffuser_Centrifugal_Compressor_Micro_GT_arXiv.pdf`
- Nhóm phân loại: `02` · Mức kiểm chứng: `CFD/FEA`. Thiết kế khí động và đánh giá CFD (ANSYS CFX) cho bộ khuếch tán dạng ống (pipe diffuser) so với khuếch tán cánh biên dạng airfoil trên máy nén ly tâm micro gas turbine.
- Điểm đọc vòng rộng: PDF tr. 1, 4, 9. Tổng: 10 trang (TB 3344.9 ký tự/trang).

### 012. 2025_vanEck_Vaneless_Gap_MGT_Mixed_Flow_Compressor.pdf
- [Mở PDF – trang 1](../02_compressor_diffuser/2025_vanEck_Vaneless_Gap_MGT_Mixed_Flow_Compressor.pdf#page=1) · Đường dẫn: `02_compressor_diffuser/2025_vanEck_Vaneless_Gap_MGT_Mixed_Flow_Compressor.pdf`
- Nhóm phân loại: `02` · Mức kiểm chứng: `CFD/FEA`. Khảo sát số về tỷ số khe không cánh (vaneless gap ratio VGR) giữa bánh công tác dòng hỗn hợp và bộ khuếch tán crossover trên 3 cấu hình máy nén MGT; khuyến nghị VGR tối ưu 1,04–1,12.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 12. Tổng: 12 trang (TB 3127.7 ký tự/trang).

### 013. 1973_NASA_TM_X_2857_Annular_Combustor_Low_Cost_Turbojet.pdf
- [Mở PDF – trang 1](../03_combustor_fuel_injection/1973_NASA_TM_X_2857_Annular_Combustor_Low_Cost_Turbojet.pdf#page=1) · Đường dẫn: `03_combustor_fuel_injection/1973_NASA_TM_X_2857_Annular_Combustor_Low_Cost_Turbojet.pdf`
- Nhóm phân loại: `03/08` · Mức kiểm chứng: `RIG TEST`. Báo cáo thực nghiệm NASA Lewis (1973): thiết kế và thử nghiệm buồng đốt hình khuyên chi phí thấp bằng tôn đục lỗ đơn giản + vòi phun simplex cho động cơ turbojet tiêu hao giá rẻ.
- Điểm đọc vòng rộng: PDF tr. 1, 6, 7. Tổng: 46 trang (TB 1590.9 ký tự/trang).

### 014. 1984_NASA_CR_168334_Aviation_Fuel_Property_Effects_Combustion.pdf
- [Mở PDF – trang 4](../03_combustor_fuel_injection/1984_NASA_CR_168334_Aviation_Fuel_Property_Effects_Combustion.pdf#page=4) · Đường dẫn: `03_combustor_fuel_injection/1984_NASA_CR_168334_Aviation_Fuel_Property_Effects_Combustion.pdf`
- Nhóm phân loại: `03` · Mức kiểm chứng: `RIG TEST`. Báo cáo 144 trang của NASA/UTRC khảo sát thực nghiệm ảnh hưởng của tính chất nhiên liệu hàng không (độ nhớt, bay hơi, thành phần thơm) tới đánh lửa, muội than và ổn định cháy buồng đốt tuốc-bin.
- Điểm đọc vòng rộng: PDF tr. 4, 15, 33. Tổng: 144 trang (TB 1373.1 ký tự/trang).

### 015. 2019_Design_Analysis_Annular_Combustion_Chamber_Micro_Turbojet.pdf
- [Mở PDF – trang 2](../03_combustor_fuel_injection/2019_Design_Analysis_Annular_Combustion_Chamber_Micro_Turbojet.pdf#page=2) · Đường dẫn: `03_combustor_fuel_injection/2019_Design_Analysis_Annular_Combustion_Chamber_Micro_Turbojet.pdf`
- Nhóm phân loại: `03` · Mức kiểm chứng: `0D/1D / GIẢI TÍCH`. Bài báo hướng dẫn từng bước quy trình tính sơ bộ kích thước, phân bố lỗ khí sơ cấp/thứ cấp/pha loãng cho buồng đốt hình khuyên micro-turbojet dựa trên các tương quan thực nghiệm.
- Điểm đọc vòng rộng: PDF tr. 2, 6. Tổng: 6 trang (TB 3328.8 ký tự/trang).

### 016. 2024_JGPP_Additively_Manufactured_Swirlers_Gas_Turbine.pdf
- [Mở PDF – trang 2](../03_combustor_fuel_injection/2024_JGPP_Additively_Manufactured_Swirlers_Gas_Turbine.pdf#page=2) · Đường dẫn: `03_combustor_fuel_injection/2024_JGPP_Additively_Manufactured_Swirlers_Gas_Turbine.pdf`
- Nhóm phân loại: `03/08` · Mức kiểm chứng: `CFD/FEA + RIG TEST`. Nghiên cứu chế tạo bộ tạo xoáy (swirler) cho buồng đốt tuốc-bin khí cỡ nhỏ (hạng 5 kN) bằng công nghệ in 3D kim loại nhằm đơn giản hóa sản xuất và rút ngắn thời gian chế tạo.
- Điểm đọc vòng rộng: PDF tr. 2, 7. Tổng: 8 trang (TB 5721.2 ký tự/trang).

### 017. 2025_Dopieralski_Multi_Fuel_Solutions_Turbine_Engines.pdf
- [Mở PDF – trang 1](../03_combustor_fuel_injection/2025_Dopieralski_Multi_Fuel_Solutions_Turbine_Engines.pdf#page=1) · Đường dẫn: `03_combustor_fuel_injection/2025_Dopieralski_Multi_Fuel_Solutions_Turbine_Engines.pdf`
- Nhóm phân loại: `03/01` · Mức kiểm chứng: `TỔNG QUAN`. Tổng quan 20 trang (2025) về các giải pháp hệ thống nhiên liệu và buồng đốt đa nhiên liệu (kerosene, diesel, nhiên liệu thay thế, hydro) cho động cơ tuốc-bin khí.
- Điểm đọc vòng rộng: PDF tr. 1, 2. Tổng: 20 trang (TB 5207.4 ký tự/trang).

### 018. 1974_NASA_TN_D_7625_Turbine_Low_Cost_Turbojet_Design_Performance.pdf
- [Mở PDF – trang 3](../04_turbine_hot_section_materials/1974_NASA_TN_D_7625_Turbine_Low_Cost_Turbojet_Design_Performance.pdf#page=3) · Đường dẫn: `04_turbine_hot_section_materials/1974_NASA_TN_D_7625_Turbine_Low_Cost_Turbojet_Design_Performance.pdf`
- Nhóm phân loại: `04/08` · Mức kiểm chứng: `RIG TEST`. Báo cáo thực nghiệm NASA (1974): thiết kế và thử nghiệm khí lạnh (cold-air) cho tuốc-bin hướng trục 1 tầng không làm mát đường kính 24,7 cm (9,72 in) dành riêng cho turbojet chi phí thấp.
- Điểm đọc vòng rộng: PDF tr. 3, 4, 11. Tổng: 21 trang (TB 1498.0 ký tự/trang).

### 019. 1994_NASA_SP_290_Glassman_Turbine_Design_and_Application_Vol1_3.pdf
- [Mở PDF – trang 5](../04_turbine_hot_section_materials/1994_NASA_SP_290_Glassman_Turbine_Design_and_Application_Vol1_3.pdf#page=5) · Đường dẫn: `04_turbine_hot_section_materials/1994_NASA_SP_290_Glassman_Turbine_Design_and_Application_Vol1_3.pdf`
- Nhóm phân loại: `04` · Mức kiểm chứng: `0D/1D / GIẢI TÍCH + TỔNG QUAN`. Giáo trình kinh điển 392 trang của NASA (Glassman, gộp đủ Tập 1–2–3): lý thuyết nhiệt động, thiết kế khí động cánh hướng trục (từ tr. 28) và tuốc-bin hướng tâm radial-inflow (từ tr. 282).
- Điểm đọc vòng rộng: PDF tr. 5, 28, 282. Tổng: 392 trang (TB 1533.7 ký tự/trang).

### 020. 1995_NASA_CR_195454_Glassman_Radial_Inflow_Turbine_Design_RTD.pdf
- [Mở PDF – trang 1](../04_turbine_hot_section_materials/1995_NASA_CR_195454_Glassman_Radial_Inflow_Turbine_Design_RTD.pdf#page=1) · Đường dẫn: `04_turbine_hot_section_materials/1995_NASA_CR_195454_Glassman_Radial_Inflow_Turbine_Design_RTD.pdf`
- Nhóm phân loại: `04` · Mức kiểm chứng: `0D/1D / GIẢI TÍCH`. Sổ tay phân tích và mã thiết kế sơ bộ 1D cho tuốc-bin hướng tâm (RTD — Radial-Inflow Turbine Design) của Glassman (NASA Lewis, 1995), có ví dụ kiểm chứng tuốc-bin 6,02 inch.
- Điểm đọc vòng rộng: PDF tr. 1, 16. Tổng: 26 trang (TB 1382.8 ký tự/trang).

### 021. 2015_JZUS_Integrated_Optimization_Radial_Turbine_Micro_GT.pdf
- [Mở PDF – trang 1](../04_turbine_hot_section_materials/2015_JZUS_Integrated_Optimization_Radial_Turbine_Micro_GT.pdf#page=1) · Đường dẫn: `04_turbine_hot_section_materials/2015_JZUS_Integrated_Optimization_Radial_Turbine_Micro_GT.pdf`
- Nhóm phân loại: `04/09` · Mức kiểm chứng: `CFD/FEA + RIG TEST`. Tối ưu tích hợp khí động–kết cấu cho tuốc-bin hướng tâm của micro gas turbine 100 kW và kiểm chứng bằng thử nghiệm mô hình khí lạnh tại ĐH Giao thông Tây An.
- Điểm đọc vòng rộng: PDF tr. 1, 3, 7. Tổng: 9 trang (TB 3675.7 ký tự/trang).

### 022. 1988_NASA_TM_100288_Zaretsky_Ceramic_Bearings_Gas_Turbine_Engines.pdf
- [Mở PDF – trang 1](../05_rotordynamics_bearings_lubrication/1988_NASA_TM_100288_Zaretsky_Ceramic_Bearings_Gas_Turbine_Engines.pdf#page=1) · Đường dẫn: `05_rotordynamics_bearings_lubrication/1988_NASA_TM_100288_Zaretsky_Ceramic_Bearings_Gas_Turbine_Engines.pdf`
- Nhóm phân loại: `05` · Mức kiểm chứng: `TỔNG QUAN + RIG TEST`. Báo cáo nền tảng của NASA Lewis (Zaretsky 1988) về ổ bi gốm và ổ bi lai (hybrid ceramic Si3N4) cho động cơ tuốc-bin khí: tuổi thọ mỏi tiếp xúc, giới hạn tốc độ DN và bôi trơn.
- Điểm đọc vòng rộng: PDF tr. 1, 13. Tổng: 16 trang (TB 3091.6 ký tự/trang).

### 023. 2000_NASA_TM_209782_DellaCorte_Foil_Air_Journal_Bearings.pdf
- [Mở PDF – trang 1](../05_rotordynamics_bearings_lubrication/2000_NASA_TM_209782_DellaCorte_Foil_Air_Journal_Bearings.pdf#page=1) · Đường dẫn: `05_rotordynamics_bearings_lubrication/2000_NASA_TM_209782_DellaCorte_Foil_Air_Journal_Bearings.pdf`
- Nhóm phân loại: `05` · Mức kiểm chứng: `0D/1D / GIẢI TÍCH + TỔNG QUAN`. Công thức kinh nghiệm kinh điển của NASA Glenn (DellaCorte & Valco) ước tính nhanh khả năng chịu tải (load capacity) cho ổ đỡ khí lá (foil air journal bearings) dùng trong máy quay không dầu.
- Điểm đọc vòng rộng: PDF tr. 1, 12. Tổng: 22 trang (TB 1887.6 ký tự/trang).

### 024. 2002_NASA_TM_2000_210059_Tribological_Limitations_Gas_Turbines.pdf
- [Mở PDF – trang 1](../05_rotordynamics_bearings_lubrication/2002_NASA_TM_2000_210059_Tribological_Limitations_Gas_Turbines.pdf#page=1) · Đường dẫn: `05_rotordynamics_bearings_lubrication/2002_NASA_TM_2000_210059_Tribological_Limitations_Gas_Turbines.pdf`
- Nhóm phân loại: `05` · Mức kiểm chứng: `TỔNG QUAN`. Báo cáo hội thảo 74 trang của NASA Glenn về các giới hạn ma sát–bôi trơn (tribology) trong động cơ tuốc-bin khí: ổ bi gốm, bôi trơn bằng chính nhiên liệu, ổ khí không dầu và lớp phủ chịu nhiệt.
- Điểm đọc vòng rộng: PDF tr. 1, 11, 14. Tổng: 74 trang (TB 2043.1 ký tự/trang).

### 025. 2008_NASA_GT2008_50377_Foil_Gas_Thrust_Bearings_Microturbomachinery.pdf
- [Mở PDF – trang 1](../05_rotordynamics_bearings_lubrication/2008_NASA_GT2008_50377_Foil_Gas_Thrust_Bearings_Microturbomachinery.pdf#page=1) · Đường dẫn: `05_rotordynamics_bearings_lubrication/2008_NASA_GT2008_50377_Foil_Gas_Thrust_Bearings_Microturbomachinery.pdf`
- Nhóm phân loại: `05/08` · Mức kiểm chứng: `RIG TEST`. Thiết kế, chế tạo chi phí thấp và thử nghiệm thực tế ổ chặn dọc trục kiểu đệm khí lá (foil gas thrust bearing) của NASA Glenn cho ứng dụng microturbomachinery.
- Điểm đọc vòng rộng: PDF tr. 1, 5, 6. Tổng: 18 trang (TB 2779.1 ký tự/trang).

### 026. 2025_TROL_Comprehensive_Review_Gas_Foil_Thrust_Bearings.pdf
- [Mở PDF – trang 1](../05_rotordynamics_bearings_lubrication/2025_TROL_Comprehensive_Review_Gas_Foil_Thrust_Bearings.pdf#page=1) · Đường dẫn: `05_rotordynamics_bearings_lubrication/2025_TROL_Comprehensive_Review_Gas_Foil_Thrust_Bearings.pdf`
- Nhóm phân loại: `05` · Mức kiểm chứng: `TỔNG QUAN`. Tổng quan cập nhật năm 2025 về cấu trúc lá đàn hồi (top foil, bump foil), lớp phủ ma sát rắn chịu nhiệt và chỉ số tốc độ DN của ổ chặn khí lá (GFTB) cho máy quay tốc độ siêu cao.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 8. Tổng: 11 trang (TB 4999.0 ký tự/trang).

### 027. 1972_NASA_19720009072_Generalized_simulation_technique_for_turbojet_engine_sy.pdf
- [Mở PDF – trang 1](../06_fadec_control_starting_diagnostics/1972_NASA_19720009072_Generalized_simulation_technique_for_turbojet_engine_sy.pdf#page=1) · Đường dẫn: `06_fadec_control_starting_diagnostics/1972_NASA_19720009072_Generalized_simulation_technique_for_turbojet_engine_sy.pdf`
- Nhóm phân loại: `06/01` · Mức kiểm chứng: `0D/1D / GIẢI TÍCH + MÔ PHỎNG`. Kỹ thuật mô phỏng động lực học tổng quát (70 trang) của NASA Lewis cho hệ thống động cơ turbojet 1 trục (kiểm chứng trên dữ liệu GE J85) phục vụ thiết kế bộ điều khiển và phân tích quá độ.
- Điểm đọc vòng rộng: PDF tr. 1, 44, 68. Tổng: 70 trang (TB 1042.5 ký tự/trang).

### 028. 1972_NASA_19720023127_Sea_level_evaluation_of_digitally_implemented_turbojet.pdf
- [Mở PDF – trang 1](../06_fadec_control_starting_diagnostics/1972_NASA_19720023127_Sea_level_evaluation_of_digitally_implemented_turbojet.pdf#page=1) · Đường dẫn: `06_fadec_control_starting_diagnostics/1972_NASA_19720023127_Sea_level_evaluation_of_digitally_implemented_turbojet.pdf`
- Nhóm phân loại: `06` · Mức kiểm chứng: `ENGINE HOT-FIRE`. Đánh giá thực nghiệm trên bệ thử mực nước biển của NASA khi thay thế bộ điều khiển thủy-cơ truyền thống bằng bộ điều khiển số (tiền thân FADEC) trên động cơ turbojet 1 trục J85-13.
- Điểm đọc vòng rộng: PDF tr. 1, 9, 24. Tổng: 29 trang (TB 1429.5 ký tự/trang).

### 029. 1974_NASA_19740013282_Self_teaching_digital_computer_program_for_fail_operati.pdf
- [Mở PDF – trang 3](../06_fadec_control_starting_diagnostics/1974_NASA_19740013282_Self_teaching_digital_computer_program_for_fail_operati.pdf#page=3) · Đường dẫn: `06_fadec_control_starting_diagnostics/1974_NASA_19740013282_Self_teaching_digital_computer_program_for_fail_operati.pdf`
- Nhóm phân loại: `06` · Mức kiểm chứng: `ENGINE HOT-FIRE`. Thuật toán điều khiển số tự học/chịu lỗi cảm biến (fail-operational control) của NASA thử nghiệm trực tiếp trên bệ thử động cơ turbojet 1 trục: tự tổng hợp tín hiệu thay thế khi mất cảm biến tốc độ hoặc áp suất.
- Điểm đọc vòng rộng: PDF tr. 3, 5, 17. Tổng: 32 trang (TB 1667.8 ký tự/trang).

### 030. 2011_NASA_20110011381_Integrated_Turbine_Based_Combined_Cycle_Dynamic_Simulat.pdf
- [Mở PDF – trang 1](../06_fadec_control_starting_diagnostics/2011_NASA_20110011381_Integrated_Turbine_Based_Combined_Cycle_Dynamic_Simulat.pdf#page=1) · Đường dẫn: `06_fadec_control_starting_diagnostics/2011_NASA_20110011381_Integrated_Turbine_Based_Combined_Cycle_Dynamic_Simulat.pdf`
- Nhóm phân loại: `06/REF` · Mức kiểm chứng: `MÔ PHỎNG`. Mô hình mô phỏng động lực học tích hợp cho hệ đẩy kết hợp tuốc-bin–scramjet (TBCC, chương trình HiTECC của NASA), có phân hệ quản lý nhiệt và hệ thống nhiên liệu.
- Điểm đọc vòng rộng: PDF tr. 1, 4, 17. Tổng: 18 trang (TB 2030.3 ký tự/trang).

### 031. 2025_Derbel_Turbojet_Performance_Subsonic_Flight_Control_Parameter.pdf
- [Mở PDF – trang 1](../06_fadec_control_starting_diagnostics/2025_Derbel_Turbojet_Performance_Subsonic_Flight_Control_Parameter.pdf#page=1) · Đường dẫn: `06_fadec_control_starting_diagnostics/2025_Derbel_Turbojet_Performance_Subsonic_Flight_Control_Parameter.pdf`
- Nhóm phân loại: `06/01` · Mức kiểm chứng: `0D/1D / GIẢI TÍCH + MÔ PHỎNG`. Mô hình toán phi tuyến cho động cơ turbojet 1 trục ở chế độ bay cận âm, đánh giá tham số Turbofan Power Ratio (TPR) làm biến điều khiển lực đẩy thay thế cho RPM/EPR truyền thống.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 11. Tổng: 12 trang (TB 4395.5 ký tự/trang).

### 032. METU_Electronic_Control_Unit_Design_Miniature_Jet_Engine_Thesis.pdf
- [Mở PDF – trang 1](../06_fadec_control_starting_diagnostics/METU_Electronic_Control_Unit_Design_Miniature_Jet_Engine_Thesis.pdf#page=1) · Đường dẫn: `06_fadec_control_starting_diagnostics/METU_Electronic_Control_Unit_Design_Miniature_Jet_Engine_Thesis.pdf`
- Nhóm phân loại: `REF` · Mức kiểm chứng: `TỔNG QUAN`. CẢNH BÁO LỆCH NỘI DUNG NGHIÊM TRỌNG: Tên file ghi luận văn ECU động cơ phản lực mini nhưng ruột PDF (177 trang, handle OpenMETU 11511/18929) thực tế là luận văn Thạc sĩ Giảng dạy tiếng Anh của Oktay Aslan (2009) về giới tính và chiến lược học tiếng Anh!
- Điểm đọc vòng rộng: PDF tr. 1, 1. Tổng: 177 trang (TB 1534.7 ký tự/trang).

### 033. 1954_NASA_19930093782_A_Method_of_Measuring_Jet_Thrust_of_Turbojet_Engines_in.pdf
- [Mở PDF – trang 1](../07_inlet_nozzle_integration/1954_NASA_19930093782_A_Method_of_Measuring_Jet_Thrust_of_Turbojet_Engines_in.pdf#page=1) · Đường dẫn: `07_inlet_nozzle_integration/1954_NASA_19930093782_A_Method_of_Measuring_Jet_Thrust_of_Turbojet_Engines_in.pdf`
- Nhóm phân loại: `07` · Mức kiểm chứng: `0D/1D / GIẢI TÍCH + ENGINE HOT-FIRE`. Báo cáo NACA (1954) kinh điển về phương pháp đo gián tiếp lực đẩy phản lực của động cơ turbojet khi lắp trên máy bay bằng thông số độ giảm áp suất qua vòi phụt cố định.
- Điểm đọc vòng rộng: PDF tr. 1, 6, 8. Tổng: 23 trang (TB 1016.0 ký tự/trang).

### 034. 1983_NASA_19830018568_Thrust_performance_of_a_variable_geometry_divergent_ex.pdf
- [Mở PDF – trang 1](../07_inlet_nozzle_integration/1983_NASA_19830018568_Thrust_performance_of_a_variable_geometry_divergent_ex.pdf#page=1) · Đường dẫn: `07_inlet_nozzle_integration/1983_NASA_19830018568_Thrust_performance_of_a_variable_geometry_divergent_ex.pdf`
- Nhóm phân loại: `07` · Mức kiểm chứng: `ENGINE HOT-FIRE`. Thử nghiệm buồng độ cao (altitude test facility) của NASA cho vòi phụt 2D hội tụ–phân kỳ không đối xứng trục trên động cơ turbojet J85-13 trên dải tỷ số áp suất vòi phụt (NPR).
- Điểm đọc vòng rộng: PDF tr. 1, 4, 32. Tổng: 40 trang (TB 2070.1 ký tự/trang).

### 035. 1992_NASA_19930002889_An_experimental_investigation_of_the_flow_in_a_diffusin.pdf
- [Mở PDF – trang 1](../07_inlet_nozzle_integration/1992_NASA_19930002889_An_experimental_investigation_of_the_flow_in_a_diffusin.pdf#page=1) · Đường dẫn: `07_inlet_nozzle_integration/1992_NASA_19930002889_An_experimental_investigation_of_the_flow_in_a_diffusin.pdf`
- Nhóm phân loại: `07` · Mức kiểm chứng: `RIG TEST`. Bài báo benchmark nổi tiếng nhất của NASA (Wellborn, Reichert, Okiishi — AIAA 92-3622) đo trường vận tốc 3D, áp suất tổng và vùng tách dòng trong ống hút cong chữ S khuếch tán (diffusing S-duct).
- Điểm đọc vòng rộng: PDF tr. 1, 2, 5. Tổng: 13 trang (TB 2614.9 ký tự/trang).

### 036. 1993_NASA_19940017118_A_study_of_the_compressible_flow_through_a_diffusing_S.pdf
- [Mở PDF – trang 1](../07_inlet_nozzle_integration/1993_NASA_19940017118_A_study_of_the_compressible_flow_through_a_diffusing_S.pdf#page=1) · Đường dẫn: `07_inlet_nozzle_integration/1993_NASA_19940017118_A_study_of_the_compressible_flow_through_a_diffusing_S.pdf`
- Nhóm phân loại: `07` · Mức kiểm chứng: `RIG TEST + CFD/FEA`. Báo cáo mở rộng 110 trang (NASA TM-106411) của Wellborn–Okiishi–Reichert về dòng nén được cận âm trong ống hút S-duct khuếch tán, kèm đối chiếu trực tiếp với bộ giải Navier-Stokes.
- Điểm đọc vòng rộng: PDF tr. 1, 18, 81. Tổng: 110 trang (TB 1226.6 ký tự/trang).

### 037. 2021_CEAS_Design_Simulation_Ejector_Nozzles_Very_Small_Turbojets.pdf
- [Mở PDF – trang 1](../07_inlet_nozzle_integration/2021_CEAS_Design_Simulation_Ejector_Nozzles_Very_Small_Turbojets.pdf#page=1) · Đường dẫn: `07_inlet_nozzle_integration/2021_CEAS_Design_Simulation_Ejector_Nozzles_Very_Small_Turbojets.pdf`
- Nhóm phân loại: `07` · Mức kiểm chứng: `TỔNG QUAN + CFD/FEA + ENGINE HOT-FIRE`. Nghiên cứu chuyên sâu về thiết kế và mô phỏng CFD (đối chiếu đo nhiệt độ luồng) cho 4 cấu hình vòi phụt ejector (tròn và đa thùy lobed) trên động cơ turbojet rất nhỏ nhằm tăng lực đẩy và hạ nhiệt khí xả (giảm IR).
- Điểm đọc vòng rộng: PDF tr. 1, 2, 10, 18. Tổng: 18 trang (TB 3784.3 ký tự/trang).

### 038. 1975_NASA_TM_X_71782_Integrally_Cast_Components_Expendable_Turbojet.pdf
- [Mở PDF – trang 1](../08_expendable_lowcost_additive_trends/1975_NASA_TM_X_71782_Integrally_Cast_Components_Expendable_Turbojet.pdf#page=1) · Đường dẫn: `08_expendable_lowcost_additive_trends/1975_NASA_TM_X_71782_Integrally_Cast_Components_Expendable_Turbojet.pdf`
- Nhóm phân loại: `08/02/04` · Mức kiểm chứng: `RIG TEST + ENGINE HOT-FIRE`. Kinh nghiệm chế tạo thực tế của NASA (Dengler 1975) khi đúc liền khối (integrally-cast) toàn bộ đĩa cánh máy nén và tuốc-bin cho 4 cụm động cơ turbojet tiêu hao đường kính 29 cm.
- Điểm đọc vòng rộng: PDF tr. 1, 6, 22. Tổng: 41 trang (TB 1245.5 ký tự/trang).

### 039. 1976_NASA_TM_X_3392_Small_LowCost_Expendable_Turbojet_Part1_Design_Fabrication.pdf
- [Mở PDF – trang 2](../08_expendable_lowcost_additive_trends/1976_NASA_TM_X_3392_Small_LowCost_Expendable_Turbojet_Part1_Design_Fabrication.pdf#page=2) · Đường dẫn: `08_expendable_lowcost_additive_trends/1976_NASA_TM_X_3392_Small_LowCost_Expendable_Turbojet_Part1_Design_Fabrication.pdf`
- Nhóm phân loại: `08/01` · Mức kiểm chứng: `ENGINE HOT-FIRE`. Báo cáo NASA TM-X-3392 Phần I (Dengler & Macioce 1976): thiết kế tổng thể, phương pháp giảm tối đa số lượng chi tiết/nguyên công và chạy thử sơ bộ 157 giờ trên 4 động cơ turbojet tiêu hao hạng 600 lbf.
- Điểm đọc vòng rộng: PDF tr. 2, 6, 21. Tổng: 52 trang (TB 1329.7 ký tự/trang).

### 040. 1976_NASA_TM_X_3463_Small_LowCost_Expendable_Turbojet_Part2_Performance.pdf
- [Mở PDF – trang 1](../08_expendable_lowcost_additive_trends/1976_NASA_TM_X_3463_Small_LowCost_Expendable_Turbojet_Part2_Performance.pdf#page=1) · Đường dẫn: `08_expendable_lowcost_additive_trends/1976_NASA_TM_X_3463_Small_LowCost_Expendable_Turbojet_Part2_Performance.pdf`
- Nhóm phân loại: `08/01` · Mức kiểm chứng: `ENGINE HOT-FIRE`. Báo cáo NASA TM-X-3463 Phần II (1976): công bố toàn bộ đặc tính lực đẩy, suất tiêu hao nhiên liệu (SFC), ảnh hưởng số Reynolds và độ bền của động cơ turbojet tiêu hao giá rẻ từ mực nước biển tới Mach 1,24.
- Điểm đọc vòng rộng: PDF tr. 1, 11, 16. Tổng: 32 trang (TB 1434.2 ký tự/trang).

### 041. 2016_NASA_M16_5440_Additive_Manufacturing_Turbopump_Part_Consolidation.pdf
- [Mở PDF – trang 1](../08_expendable_lowcost_additive_trends/2016_NASA_M16_5440_Additive_Manufacturing_Turbopump_Part_Consolidation.pdf#page=1) · Đường dẫn: `08_expendable_lowcost_additive_trends/2016_NASA_M16_5440_Additive_Manufacturing_Turbopump_Part_Consolidation.pdf`
- Nhóm phân loại: `REF/08` · Mức kiểm chứng: `TỔNG QUAN`. Tóm tắt 1 trang (JANNAF 2016, NASA Marshall) về ứng dụng in 3D kim loại vào thiết kế mới bơm tuốc-bin oxy lỏng (LOX turbopump) để hợp nhất chi tiết.
- Điểm đọc vòng rộng: PDF tr. 1. Tổng: 1 trang (TB 839.0 ký tự/trang).

### 042. 2023_IJAMT_Integration_Combustor_Recuperator_MGT_Additive_Manufacturing.pdf
- [Mở PDF – trang 1](../08_expendable_lowcost_additive_trends/2023_IJAMT_Integration_Combustor_Recuperator_MGT_Additive_Manufacturing.pdf#page=1) · Đường dẫn: `08_expendable_lowcost_additive_trends/2023_IJAMT_Integration_Combustor_Recuperator_MGT_Additive_Manufacturing.pdf`
- Nhóm phân loại: `08/03` · Mức kiểm chứng: `TỔNG QUAN + CFD/FEA`. Nghiên cứu hợp nhất buồng đốt và bộ hồi nhiệt (combustor–recuperator integration) của micro gas turbine bằng công nghệ in 3D kim loại nhằm nâng hiệu suất và giảm chi tiết lắp ghép.
- Điểm đọc vòng rộng: PDF tr. 1, 17. Tổng: 23 trang (TB 3948.7 ký tự/trang).

### 043. 2024_JGPP_Turbofan_Derived_from_Micro_Turbojet_Engine.pdf
- [Mở PDF – trang 1](../08_expendable_lowcost_additive_trends/2024_JGPP_Turbofan_Derived_from_Micro_Turbojet_Engine.pdf#page=1) · Đường dẫn: `08_expendable_lowcost_additive_trends/2024_JGPP_Turbofan_Derived_from_Micro_Turbojet_Engine.pdf`
- Nhóm phân loại: `08/01` · Mức kiểm chứng: `CFD/FEA`. Nghiên cứu của KARI (Hàn Quốc) về việc phát triển động cơ micro-turbofan bằng cách ghép thêm mô-đun quạt phía trước lõi micro-turboprop/turbojet thương mại (dùng CFD và FEA).
- Điểm đọc vòng rộng: PDF tr. 1, 7. Tổng: 8 trang (TB 3658.1 ký tự/trang).

### 044. 2024_Zhang_Innovative_Design_Fast_Iterative_LowCost_Micro_Turbojet.pdf
- [Mở PDF – trang 1](../08_expendable_lowcost_additive_trends/2024_Zhang_Innovative_Design_Fast_Iterative_LowCost_Micro_Turbojet.pdf#page=1) · Đường dẫn: `08_expendable_lowcost_additive_trends/2024_Zhang_Innovative_Design_Fast_Iterative_LowCost_Micro_Turbojet.pdf`
- Nhóm phân loại: `08` · Mức kiểm chứng: `TỔNG QUAN + RIG TEST`. Bài hội nghị ngắn (7 trang, 2024) về thiết kế tối giản, nguồn linh kiện COTS và quy trình chế tạo lặp nhanh giá rẻ cho nguyên mẫu micro-turbojet cỡ nhỏ.
- Điểm đọc vòng rộng: PDF tr. 1, 3. Tổng: 7 trang (TB 2693.4 ký tự/trang).

### 045. 2026_Boretti_Metal_Additive_Manufacturing_UAV_Gas_Turbine_Propulsion_Review.pdf
- [Mở PDF – trang 1](../08_expendable_lowcost_additive_trends/2026_Boretti_Metal_Additive_Manufacturing_UAV_Gas_Turbine_Propulsion_Review.pdf#page=1) · Đường dẫn: `08_expendable_lowcost_additive_trends/2026_Boretti_Metal_Additive_Manufacturing_UAV_Gas_Turbine_Propulsion_Review.pdf`
- Nhóm phân loại: `08/11` · Mức kiểm chứng: `TỔNG QUAN`. Tổng quan cập nhật năm 2026 (*Frontiers in Materials*) về in 3D kim loại (LPBF/DMLS) cho động cơ tuốc-bin khí UAV: in nguyên khối vỏ & kênh dẫn khí, rút ngắn lắp ráp, vật liệu siêu hợp kim và giới hạn ứng dụng.
- Điểm đọc vòng rộng: PDF tr. 1, 4, 7. Tổng: 16 trang (TB 6006.9 ký tự/trang).

### 046. D01_2026_Generative_Diffusion_3D_Turbomachinery_Centrifugal_arXiv2607.27093.pdf
- [Mở PDF – trang 1](../09_ai_turbomachinery_performance/D01_2026_Generative_Diffusion_3D_Turbomachinery_Centrifugal_arXiv2607.27093.pdf#page=1) · Đường dẫn: `09_ai_turbomachinery_performance/D01_2026_Generative_Diffusion_3D_Turbomachinery_Centrifugal_arXiv2607.27093.pdf`
- Nhóm phân loại: `09/02` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. Công trình của Imperial College London (2026): khung thiết kế ngược 3D cho máy nén ly tâm dùng mô hình Khuếch tán Sinh (Generative Diffusion Model) mã hóa trực tiếp hình học 3D cánh nén.
- Điểm đọc vòng rộng: PDF tr. 1, 3, 20. Tổng: 21 trang (TB 3250.0 ký tự/trang).

### 047. D02_2022_JGPPS_ML_Based_Design_Optimization_Centrifugal_Impellers.pdf
- [Mở PDF – trang 1](../09_ai_turbomachinery_performance/D02_2022_JGPPS_ML_Based_Design_Optimization_Centrifugal_Impellers.pdf#page=1) · Đường dẫn: `09_ai_turbomachinery_performance/D02_2022_JGPPS_ML_Based_Design_Optimization_Centrifugal_Impellers.pdf`
- Nhóm phân loại: `09/02` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. Kết hợp thiết kế 1D nhanh với học máy (ML) để tối ưu họ bánh công tác máy nén ly tâm (hệ số lưu lượng 0,18–0,22), giảm số lần chạy CFD 3D.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 10. Tổng: 11 trang (TB 2824.5 ký tự/trang).

### 048. D03_2023_Thermodynamics_Active_ML_Centrifugal_Compressors_arXiv2309.02818.pdf
- [Mở PDF – trang 1](../09_ai_turbomachinery_performance/D03_2023_Thermodynamics_Active_ML_Centrifugal_Compressors_arXiv2309.02818.pdf#page=1) · Đường dẫn: `09_ai_turbomachinery_performance/D03_2023_Thermodynamics_Active_ML_Centrifugal_Compressors_arXiv2309.02818.pdf`
- Nhóm phân loại: `09/02` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK`. Kết hợp mô hình nhiệt động học vật lý của máy nén ly tâm với Học Chủ động (Active Machine Learning) để tăng tốc tối ưu thiết kế công nghiệp (đã triển khai sản xuất tại Baker Hughes).
- Điểm đọc vòng rộng: PDF tr. 1, 3, 4. Tổng: 6 trang (TB 3990.8 ký tự/trang).

### 049. D04_2026_PINN_Pressure_Driven_Turbine_Blade_Optimization_arXiv2611.05691.pdf
- [Mở PDF – trang 1](../09_ai_turbomachinery_performance/D04_2026_PINN_Pressure_Driven_Turbine_Blade_Optimization_arXiv2611.05691.pdf#page=1) · Đường dẫn: `09_ai_turbomachinery_performance/D04_2026_PINN_Pressure_Driven_Turbine_Blade_Optimization_arXiv2611.05691.pdf`
- Nhóm phân loại: `09/04` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. Phương pháp Mạng Nơ-ron Tích hợp Vật lý (PINN) kết hợp biểu diễn cánh khả vi để tối ưu ngược biên dạng cánh tuốc-bin theo phân bố áp suất bề mặt mục tiêu (Ruhr Univ. Bochum, 2026).
- Điểm đọc vòng rộng: PDF tr. 1, 8, 15. Tổng: 18 trang (TB 3986.7 ký tự/trang).

### 050. D05_2026_MultiFidelity_Surrogate_Turbomachinery_Optimization_arXiv2609.11111.pdf
- [Mở PDF – trang 1](../09_ai_turbomachinery_performance/D05_2026_MultiFidelity_Surrogate_Turbomachinery_Optimization_arXiv2609.11111.pdf#page=1) · Đường dẫn: `09_ai_turbomachinery_performance/D05_2026_MultiFidelity_Surrogate_Turbomachinery_Optimization_arXiv2609.11111.pdf`
- Nhóm phân loại: `09/02/04` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. Mô hình đại diện đa độ tin cậy (Multi-Fidelity Surrogate — MSFO kết hợp DBSCAN & Kriging, ĐH Giao thông Tây An / ASME GT2023) nâng khả năng tìm kiếm cục bộ cho tối ưu cánh turbomachinery.
- Điểm đọc vòng rộng: PDF tr. 1, 3, 8. Tổng: 10 trang (TB 4117.2 ký tự/trang).

### 051. D06_2021_Inverse_Aerodynamic_Design_Gas_Turbine_Blades_ML_arXiv2108.10163.pdf
- [Mở PDF – trang 1](../09_ai_turbomachinery_performance/D06_2021_Inverse_Aerodynamic_Design_Gas_Turbine_Blades_ML_arXiv2108.10163.pdf#page=1) · Đường dẫn: `09_ai_turbomachinery_performance/D06_2021_Inverse_Aerodynamic_Design_Gas_Turbine_Blades_ML_arXiv2108.10163.pdf`
- Nhóm phân loại: `09/04` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. Công trình của GE Research (2021): khung thiết kế ngược tường minh bằng Học máy Xác suất (Invertible Neural Network + Gaussian Process — PMI) cho biên dạng cánh tuốc-bin khí 2D/3D.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 19. Tổng: 22 trang (TB 3111.9 ký tự/trang).

### 052. D07_2026_RL_Augmented_Liquid_Fueled_Combustor_Lean_Blowout_arXiv2607.19281.pdf
- [Mở PDF – trang 1](../09_ai_turbomachinery_performance/D07_2026_RL_Augmented_Liquid_Fueled_Combustor_Lean_Blowout_arXiv2607.19281.pdf#page=1) · Đường dẫn: `09_ai_turbomachinery_performance/D07_2026_RL_Augmented_Liquid_Fueled_Combustor_Lean_Blowout_arXiv2607.19281.pdf`
- Nhóm phân loại: `09/03` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. Mô hình mạng lò phản ứng tăng cường Học tăng cường (RL-Augmented Reactor Network, LSU & Argonne 2026) dự đoán giới hạn tắt lửa nghèo nhiên liệu (Lean Blowout — LBO) trong buồng đốt nhiên liệu lỏng.
- Điểm đọc vòng rộng: PDF tr. 1, 3, 11. Tổng: 14 trang (TB 3489.2 ký tự/trang).

### 053. D08_2025_Domain_Informed_ML_Gas_Turbine_Operation_arXiv2507.08697.pdf
- [Mở PDF – trang 1](../09_ai_turbomachinery_performance/D08_2025_Domain_Informed_ML_Gas_Turbine_Operation_arXiv2507.08697.pdf#page=1) · Đường dẫn: `09_ai_turbomachinery_performance/D08_2025_Domain_Informed_ML_Gas_Turbine_Operation_arXiv2507.08697.pdf`
- Nhóm phân loại: `09/06` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK`. Khung tối ưu vận hành tuốc-bin khí tích hợp tri thức chuyên ngành và ML (MAD-OPT, UCL/Cambridge/Alan Turing 2025) trên dữ liệu cảm biến thực (áp suất xả máy nén CDP, nhiệt độ...).
- Điểm đọc vòng rộng: PDF tr. 1, 8, 15. Tổng: 19 trang (TB 3499.1 ký tự/trang).

### 054. D09_2024_AIAA_Denoising_Diffusion_Surrogate_Airfoil_Flow.pdf
- [Mở PDF – trang 1](../09_ai_turbomachinery_performance/D09_2024_AIAA_Denoising_Diffusion_Surrogate_Airfoil_Flow.pdf#page=1) · Đường dẫn: `09_ai_turbomachinery_performance/D09_2024_AIAA_Denoising_Diffusion_Surrogate_Airfoil_Flow.pdf`
- Nhóm phân loại: `09` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. Bài báo *AIAA Journal* (51 trang, 81 trích dẫn) về mô hình đại diện Diffusion xác suất có ước lượng độ bất định (DDPM / Flow Matching) mô phỏng trường dòng quanh biên dạng cánh ở Reynolds thấp.
- Điểm đọc vòng rộng: PDF tr. 1, 9, 29. Tổng: 51 trang (TB 2372.0 ký tự/trang).

### 055. A01_2025_ChatCFD_LLM_Agent_End_to_End_CFD_Automation_arXiv2506.02019.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/A01_2025_ChatCFD_LLM_Agent_End_to_End_CFD_Automation_arXiv2506.02019.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/A01_2025_ChatCFD_LLM_Agent_End_to_End_CFD_Automation_arXiv2506.02019.pdf`
- Nhóm phân loại: `10` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. ChatCFD (ĐH Bắc Hàng, 2025): hệ thống đa tác tử LLM tích hợp cơ sở tri thức có cấu trúc, định vị lỗi và phản tư tự động chạy trọn gói mô phỏng OpenFOAM.
- Điểm đọc vòng rộng: PDF tr. 1, 1, 19. Tổng: 26 trang (TB 3378.9 ký tự/trang).

### 056. A02_2025_FoamAgent_2_0_MultiAgent_OpenFOAM_CFD_arXiv2509.18178.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/A02_2025_FoamAgent_2_0_MultiAgent_OpenFOAM_CFD_arXiv2509.18178.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/A02_2025_FoamAgent_2_0_MultiAgent_OpenFOAM_CFD_arXiv2509.18178.pdf`
- Nhóm phân loại: `10` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. Foam-Agent 2.0 (RPI & UCSD, 2025): khung đa tác tử mô-đun dùng chuẩn **MCP** tự động hóa toàn trình OpenFOAM từ prompt (nhập/tạo lưới Gmsh, sinh job HPC, chạy giải và trực quan hóa).
- Điểm đọc vòng rộng: PDF tr. 1, 1, 17. Tổng: 28 trang (TB 2494.5 ký tự/trang).

### 057. A03_2024_MetaOpenFOAM_LLM_MultiAgent_CFD_arXiv2407.21320.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/A03_2024_MetaOpenFOAM_LLM_MultiAgent_CFD_arXiv2407.21320.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/A03_2024_MetaOpenFOAM_LLM_MultiAgent_CFD_arXiv2407.21320.pdf`
- Nhóm phân loại: `10` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. MetaOpenFOAM (Viện Động cơ Hàng không — ĐH Thanh Hoa, 2024): hệ đa tác tử tiên phong kết hợp MetaGPT + RAG trên kho tutorial OpenFOAM để tự động chạy CFD từ ngôn ngữ tự nhiên.
- Điểm đọc vòng rộng: PDF tr. 1, 5, 20. Tổng: 34 trang (TB 1701.6 ký tự/trang).

### 058. A04_2025_OptMetaOpenFOAM_LLM_Sensitivity_Optimization_CFD_arXiv2503.01273.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/A04_2025_OptMetaOpenFOAM_LLM_Sensitivity_Optimization_CFD_arXiv2503.01273.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/A04_2025_OptMetaOpenFOAM_LLM_Sensitivity_Optimization_CFD_arXiv2503.01273.pdf`
- Nhóm phân loại: `10/09` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. OptMetaOpenFOAM (2025): mở rộng MetaOpenFOAM bằng Chain-of-Thought nối trực tiếp kết quả chạy OpenFOAM với thư viện phân tích độ nhạy và tối ưu tham số tự động.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 11. Tổng: 26 trang (TB 2544.0 ký tự/trang).

### 059. A05_2025_FineTuning_LLM_Automating_CFD_NL2FOAM_arXiv2504.09602.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/A05_2025_FineTuning_LLM_Automating_CFD_NL2FOAM_arXiv2504.09602.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/A05_2025_FineTuning_LLM_Automating_CFD_NL2FOAM_arXiv2504.09602.pdf`
- Nhóm phân loại: `10` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK`. NL2FOAM (ĐH Bắc Kinh, 2025): tinh chỉnh (fine-tuning) mô hình mã nguồn mở cỡ nhỏ (Qwen2.5-7B) với dữ liệu CoT để tự động sinh cấu hình OpenFOAM chạy cục bộ không phụ thuộc API đóng.
- Điểm đọc vòng rộng: PDF tr. 1, 4, 7. Tổng: 19 trang (TB 1863.5 ký tự/trang).

### 060. A06_2026_CFD_Forge_Physics_Constrained_Agentic_CFD_arXiv2610.14104.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/A06_2026_CFD_Forge_Physics_Constrained_Agentic_CFD_arXiv2610.14104.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/A06_2026_CFD_Forge_Physics_Constrained_Agentic_CFD_arXiv2610.14104.pdf`
- Nhóm phân loại: `10/07` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. CFD Forge (Carnegie Mellon University, 2026): khung agent OpenFOAM có bộ kiểm tra ràng buộc vật lý tự động (physics-constrained acceptance checks) thử nghiệm trên dòng vòi phụt (nozzle) và bậc nhảy.
- Điểm đọc vòng rộng: PDF tr. 1, 3, 21. Tổng: 32 trang (TB 3015.3 ký tự/trang).

### 061. A07_2025_LLM_Driven_Development_of_Turbulence_Models_arXiv2505.01681.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/A07_2025_LLM_Driven_Development_of_Turbulence_Models_arXiv2505.01681.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/A07_2025_LLM_Driven_Development_of_Turbulence_Models_arXiv2505.01681.pdf`
- Nhóm phân loại: `10/09` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. Dùng LLM suy luận (DeepSeek-R1) trong vòng lặp khép kín cùng kỹ sư để phát triển và cải tiến mô hình rối vùng sát thành (wall-modeled LES) cho dòng chênh áp ngược và hệ quay.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 16. Tổng: 24 trang (TB 2547.2 ký tự/trang).

### 062. A08_2024_LLM_ReAct_Gas_Path_Analysis_Gas_Turbines_arXiv2406.07572.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/A08_2024_LLM_ReAct_Gas_Path_Analysis_Gas_Turbines_arXiv2406.07572.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/A08_2024_LLM_ReAct_Gas_Path_Analysis_Gas_Turbines_arXiv2406.07572.pdf`
- Nhóm phân loại: `10/01/06` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK`. Nghiên cứu của ĐH Thanh Hoa (2024): áp dụng mẫu ReAct chuyên miền để LLM gọi công cụ nhiệt động học thực hiện phân tích đường khí (gas path analysis) cho động cơ tuốc-bin khí.
- Điểm đọc vòng rộng: PDF tr. 1, 3, 6. Tổng: 14 trang (TB 3384.1 ký tự/trang).

### 063. A09_2025_OpenFOAMGPT_RAG_LLM_Agent_CFD_PoF.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/A09_2025_OpenFOAMGPT_RAG_LLM_Agent_CFD_PoF.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/A09_2025_OpenFOAMGPT_RAG_LLM_Agent_CFD_PoF.pdf`
- Nhóm phân loại: `10` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. OpenFOAMGPT (*Physics of Fluids* 2025, 136 trích dẫn): tác tử LLM kết hợp RAG cho OpenFOAM dùng GPT-4o và mô hình suy luận, đánh giá trên nhiều lớp bài toán thủy-khí động học.
- Điểm đọc vòng rộng: PDF tr. 1, 6, 19. Tổng: 25 trang (TB 1552.0 ký tự/trang).

### 064. B01_2025_MDO_Agent_LLM_Gas_Turbine_Blades_arXiv2511.17511.pdf
- [Mở PDF – trang 7](../10_llm_agents_cad_cfd_mdo/B01_2025_MDO_Agent_LLM_Gas_Turbine_Blades_arXiv2511.17511.pdf#page=7) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/B01_2025_MDO_Agent_LLM_Gas_Turbine_Blades_arXiv2511.17511.pdf`
- Nhóm phân loại: `10/04` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. MDO Agent điều khiển bởi LLM (ĐH Chiết Giang, 49 trang, 2025): hệ 4 tác tử (Designer, Modeler, Verifier, Optimizer) khép kín từ yêu cầu thiết kế → CAD tham số → FEA/CFD, **kiểm chứng trực tiếp trên cánh tuốc-bin khí**.
- Điểm đọc vòng rộng: PDF tr. 7, 24, 42. Tổng: 49 trang (TB 1262.0 ký tự/trang).

### 065. B02_2026_LLM_Aided_DFM_MultiAgent_CAD_Redesign_arXiv2609.05559.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/B02_2026_LLM_Aided_DFM_MultiAgent_CAD_Redesign_arXiv2609.05559.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/B02_2026_LLM_Aided_DFM_MultiAgent_CAD_Redesign_arXiv2609.05559.pdf`
- Nhóm phân loại: `10/08` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK`. Hệ đa tác tử DFM-Redesign (Northwestern University, 2026): *DFM Reviewer* đề xuất chỉnh sửa dễ chế tạo + *CAD Modifier* tự viết/sửa mã CadQuery 3D kèm kiểm tra thị giác bảo toàn ý đồ thiết kế.
- Điểm đọc vòng rộng: PDF tr. 1, 5, 18. Tổng: 21 trang (TB 2737.0 ký tự/trang).

### 066. B03_2026_Design_to_Plan_LLM_Process_Planning_CAD_arXiv2608.24039.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/B03_2026_Design_to_Plan_LLM_Process_Planning_CAD_arXiv2608.24039.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/B03_2026_Design_to_Plan_LLM_Process_Planning_CAD_arXiv2608.24039.pdf`
- Nhóm phân loại: `10/08` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK`. Design-to-Plan (A*STAR SIMTech Singapore, 46 trang, 2026): đa tác tử LLM kết hợp nhận diện đặc trưng CAD 3D + bản vẽ 2D + cơ sở tri thức 6 nguồn để lập quy trình công nghệ chế tạo (CAPP).
- Điểm đọc vòng rộng: PDF tr. 1, 15, 37. Tổng: 46 trang (TB 2461.6 ký tự/trang).

### 067. B04_2026_LLM_Visual_Code_Completion_Aerospace_Geometry_arXiv2606.16806.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/B04_2026_LLM_Visual_Code_Completion_Aerospace_Geometry_arXiv2606.16806.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/B04_2026_LLM_Visual_Code_Completion_Aerospace_Geometry_arXiv2606.16806.pdf`
- Nhóm phân loại: `10` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK`. Copilot lập trình trực quan bằng LLM cho thiết kế hình học hàng không (Univ. of Southampton, 2026), kèm thư viện Wingbuilder (Grasshopper) và thử nghiệm với kỹ sư hàng không thực tế.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 5. Tổng: 12 trang (TB 3182.1 ký tự/trang).

### 068. B05_2025_LLMs_for_Computer_Aided_Design_Survey_arXiv2505.08137.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/B05_2025_LLMs_for_Computer_Aided_Design_Survey_arXiv2505.08137.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/B05_2025_LLMs_for_Computer_Aided_Design_Survey_arXiv2505.08137.pdf`
- Nhóm phân loại: `10` · Mức kiểm chứng: `TỔNG QUAN`. Bài tổng quan hệ thống 39 trang (Univ. of Melbourne & NTU, 2025) phân loại 6 nhóm ứng dụng LLM trong thiết kế CAD 3D tham số, sinh mã hình học và sửa đổi kỹ thuật.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 28. Tổng: 39 trang (TB 4312.6 ký tự/trang).

### 069. B06_2024_Large_Language_Models_for_Manufacturing_arXiv2410.21418.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/B06_2024_Large_Language_Models_for_Manufacturing_arXiv2410.21418.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/B06_2024_Large_Language_Models_for_Manufacturing_arXiv2410.21418.pdf`
- Nhóm phân loại: `10/11` · Mức kiểm chứng: `TỔNG QUAN`. Bài khảo sát lớn 52 trang (2024) về ứng dụng LLM trong toàn vòng đời sản xuất: thiết kế sản phẩm, FreeCAD, lập kế hoạch quy trình, robot công nghiệp và đảm bảo chất lượng.
- Điểm đọc vòng rộng: PDF tr. 1, 9, 20. Tổng: 52 trang (TB 3370.0 ký tự/trang).

### 070. B07_2025_CAD_Llama_LLM_Parametric_3D_CAD_CVPR.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/B07_2025_CAD_Llama_LLM_Parametric_3D_CAD_CVPR.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/B07_2025_CAD_Llama_LLM_Parametric_3D_CAD_CVPR.pdf`
- Nhóm phân loại: `10` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK`. CAD-Llama (*CVPR 2025*, 168 trích dẫn, ĐH Phúc Đán): tinh chỉnh LLM sinh trực tiếp chuỗi lệnh dựng hình CAD 3D tham số có cấu trúc phân cấp từ mô tả văn bản.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 8. Tổng: 31 trang (TB 3425.1 ký tự/trang).

### 071. B08_2024_Frontiers_Knowledge_Sharing_Manufacturing_LLM.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/B08_2024_Frontiers_Knowledge_Sharing_Manufacturing_LLM.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/B08_2024_Frontiers_Knowledge_Sharing_Manufacturing_LLM.pdf`
- Nhóm phân loại: `10/11` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK`. Nghiên cứu thực tế (*Frontiers in AI* 2024, 150 trích dẫn, TU Delft) về sử dụng công cụ hỏi đáp LLM chia sẻ tri thức vận hành và xử lý sự cố trong nhà máy sản xuất.
- Điểm đọc vòng rộng: PDF tr. 1, 3, 6. Tổng: 10 trang (TB 4901.1 ký tự/trang).

### 072. B10_2026_NASA_20260002291_AI_Assisted_Ideation_Mission_Critical_Eng.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/B10_2026_NASA_20260002291_AI_Assisted_Ideation_Mission_Critical_Eng.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/B10_2026_NASA_20260002291_AI_Assisted_Ideation_Mission_Critical_Eng.pdf`
- Nhóm phân loại: `10/REF` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK`. Nghiên cứu thí điểm của NASA (ASME IDETC 2026) đánh giá thực nghiệm có nhóm đối chứng về ảnh hưởng của LLM tới chất lượng ý tưởng thiết kế trong kỹ thuật trọng yếu (mission-critical).
- Điểm đọc vòng rộng: PDF tr. 1, 3, 10. Tổng: 21 trang (TB 3658.4 ký tự/trang).

### 073. C01_2026_AgentAM_AI_Agent_Spatter_Defect_LPBF_Optimization_arXiv2611.05171.pdf
- [Mở PDF – trang 1](../11_ai_llm_am_process_quality/C01_2026_AgentAM_AI_Agent_Spatter_Defect_LPBF_Optimization_arXiv2611.05171.pdf#page=1) · Đường dẫn: `11_ai_llm_am_process_quality/C01_2026_AgentAM_AI_Agent_Spatter_Defect_LPBF_Optimization_arXiv2611.05171.pdf`
- Nhóm phân loại: `11/08` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. AgentAM (CMU, 52 trang, 2026): tác tử LLM kết nối **MCP** với mô hình surrogate huấn luyện từ 279 ca CFD bể nóng chảy để tối ưu công suất–tốc độ laser LPBF, giảm bắn tóe (spatter) và tránh keyhole/lack-of-fusion.
- Điểm đọc vòng rộng: PDF tr. 1, 6, 26. Tổng: 52 trang (TB 2555.6 ký tự/trang).

### 074. C02_2025_AdditiveLLM_LLMs_Predict_Defects_Metal_AM_arXiv2501.17784.pdf
- [Mở PDF – trang 1](../11_ai_llm_am_process_quality/C02_2025_AdditiveLLM_LLMs_Predict_Defects_Metal_AM_arXiv2501.17784.pdf#page=1) · Đường dẫn: `11_ai_llm_am_process_quality/C02_2025_AdditiveLLM_LLMs_Predict_Defects_Metal_AM_arXiv2501.17784.pdf`
- Nhóm phân loại: `11` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK`. AdditiveLLM (CMU, 2025): tinh chỉnh các LLM gọn (Llama-3 1B, T5) dự đoán trực tiếp chế độ khuyết tật in 3D kim loại LPBF từ mô tả thông số vật liệu, công suất và tốc độ quét.
- Điểm đọc vòng rộng: PDF tr. 1, 4, 13. Tổng: 21 trang (TB 1550.8 ký tự/trang).

### 075. C03_2026_Domain_Adapted_LLMs_Additive_Manufacturing_arXiv2603.22017.pdf
- [Mở PDF – trang 1](../11_ai_llm_am_process_quality/C03_2026_Domain_Adapted_LLMs_Additive_Manufacturing_arXiv2603.22017.pdf#page=1) · Đường dẫn: `11_ai_llm_am_process_quality/C03_2026_Domain_Adapted_LLMs_Additive_Manufacturing_arXiv2603.22017.pdf`
- Nhóm phân loại: `11` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK`. Nghiên cứu 52 trang (CMU, 2026 — họ AdditiveLLM2): thích nghi chuyên miền (DAPT + instruction tuning đa phương thức văn bản/ảnh) trên Gemma & Qwen cho bài toán in 3D kim loại.
- Điểm đọc vòng rộng: PDF tr. 1, 15, 29. Tổng: 52 trang (TB 1647.3 ký tự/trang).

### 076. C04_2024_AMGPT_LLM_Contextual_Querying_Additive_Mfg_arXiv2406.00031.pdf
- [Mở PDF – trang 1](../11_ai_llm_am_process_quality/C04_2024_AMGPT_LLM_Contextual_Querying_Additive_Mfg_arXiv2406.00031.pdf#page=1) · Đường dẫn: `11_ai_llm_am_process_quality/C04_2024_AMGPT_LLM_Contextual_Querying_Additive_Mfg_arXiv2406.00031.pdf`
- Nhóm phân loại: `11` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK`. AMGPT (CMU, 54 trang, 2024): hệ thống RAG chuyên sâu cho sản xuất bồi đắp kim loại, hỗ trợ kỹ sư tra cứu mối quan hệ quy trình–vi cấu trúc–tính chất (có cả đánh giá trên Inconel).
- Điểm đọc vòng rộng: PDF tr. 1, 10, 27, 30. Tổng: 54 trang (TB 2030.9 ký tự/trang).

### 077. C05_2025_LLM_Metal_AM_Knowledge_Graph_Decision_Support_arXiv2505.20308.pdf
- [Mở PDF – trang 1](../11_ai_llm_am_process_quality/C05_2025_LLM_Metal_AM_Knowledge_Graph_Decision_Support_arXiv2505.20308.pdf#page=1) · Đường dẫn: `11_ai_llm_am_process_quality/C05_2025_LLM_Metal_AM_Knowledge_Graph_Decision_Support_arXiv2505.20308.pdf`
- Nhóm phân loại: `11/08` · Mức kiểm chứng: `TỔNG QUAN + AI / SURROGATE BENCHMARK`. Bài hội nghị ngắn 4 trang (ASPEN 2025): ghép Đồ thị Tri thức in 3D kim loại (hợp kim Ti-6Al-4V, quy trình, xử lý nhiệt) với LLM few-shot để hỗ trợ ra quyết định công nghệ bằng ngôn ngữ tự nhiên.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 4. Tổng: 4 trang (TB 4969.5 ký tự/trang).

### 078. C06_2026_Knowledge_Driven_LLM_Explainable_Defect_Mitigation_AM_arXiv2605.01100.pdf
- [Mở PDF – trang 1](../11_ai_llm_am_process_quality/C06_2026_Knowledge_Driven_LLM_Explainable_Defect_Mitigation_AM_arXiv2605.01100.pdf#page=1) · Đường dẫn: `11_ai_llm_am_process_quality/C06_2026_Knowledge_Driven_LLM_Explainable_Defect_Mitigation_AM_arXiv2605.01100.pdf`
- Nhóm phân loại: `11` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK`. Hệ hỗ trợ ra quyết định dùng LLM kết hợp ontology/tri thức cấu trúc (UMass Dartmouth, 2026) để chẩn đoán có giải thích và gợi ý biện pháp khắc phục khuyết tật trong in LPBF.
- Điểm đọc vòng rộng: PDF tr. 1, 5, 24. Tổng: 28 trang (TB 3227.6 ký tự/trang).

### 079. C07_2026_LLM_ADAM_Agent_PrePrint_Anomaly_Detection_AM_arXiv2605.03328.pdf
- [Mở PDF – trang 1](../11_ai_llm_am_process_quality/C07_2026_LLM_ADAM_Agent_PrePrint_Anomaly_Detection_AM_arXiv2605.03328.pdf#page=1) · Đường dẫn: `11_ai_llm_am_process_quality/C07_2026_LLM_ADAM_Agent_PrePrint_Anomaly_Detection_AM_arXiv2605.03328.pdf`
- Nhóm phân loại: `11` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + RIG TEST`. LLM-ADAM (UIUC, 2026): khung tác tử LLM phát hiện bất thường **trước khi in (pre-print anomaly detection)** trên nhiều máy in, vật liệu và lớp lỗi nhằm chặn hỏng ngay từ đầu.
- Điểm đọc vòng rộng: PDF tr. 1, 6. Tổng: 24 trang (TB 2379.7 ký tự/trang).

### 080. E01_2021_PATO_Producibility_Aware_Topology_Opt_DL_Metal_AM_arXiv2112.04552.pdf
- [Mở PDF – trang 1](../11_ai_llm_am_process_quality/E01_2021_PATO_Producibility_Aware_Topology_Opt_DL_Metal_AM_arXiv2112.04552.pdf#page=1) · Đường dẫn: `11_ai_llm_am_process_quality/E01_2021_PATO_Producibility_Aware_Topology_Opt_DL_Metal_AM_arXiv2112.04552.pdf`
- Nhóm phân loại: `11/08` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA`. PATO (GE Research & PARC, 2021): tối ưu hóa topo nhận thức khả năng in 3D kim loại — nhúng mạng Deep Learning dự đoán chỉ số nứt/ứng suất dư LPBF trực tiếp vào vòng lặp tối ưu hình học.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 4, 14. Tổng: 16 trang (TB 4174.0 ký tự/trang).

### 081. E02_2022_MeltpoolNet_ML_Metal_AM_MeltPool_Prediction_arXiv2201.11662.pdf
- [Mở PDF – trang 1](../11_ai_llm_am_process_quality/E02_2022_MeltpoolNet_ML_Metal_AM_MeltPool_Prediction_arXiv2201.11662.pdf#page=1) · Đường dẫn: `11_ai_llm_am_process_quality/E02_2022_MeltpoolNet_ML_Metal_AM_MeltPool_Prediction_arXiv2201.11662.pdf`
- Nhóm phân loại: `11` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + RIG TEST`. MeltpoolNet (CMU, 51 trang, 2022): bộ chuẩn dữ liệu đa hợp kim (gồm cả Inconel) và đánh giá toàn diện các thuật toán ML dự đoán kích thước bể nóng chảy và khuyết tật in 3D kim loại.
- Điểm đọc vòng rộng: PDF tr. 1, 6, 30, 42. Tổng: 51 trang (TB 1803.0 ký tự/trang).

### 082. E03_2023_Physics_Based_ML_Digital_Twin_LPBF_arXiv2311.07821.pdf
- [Mở PDF – trang 1](../11_ai_llm_am_process_quality/E03_2023_Physics_Based_ML_Digital_Twin_LPBF_arXiv2311.07821.pdf#page=1) · Đường dẫn: `11_ai_llm_am_process_quality/E03_2023_Physics_Based_ML_Digital_Twin_LPBF_arXiv2311.07821.pdf`
- Nhóm phân loại: `11` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + RIG TEST`. Bản sao số (Digital Twin) cho quy trình LPBF kết hợp vật lý tham số hóa và học máy xác suất (Northwestern Univ., 44 trang, 2023), có kiểm chứng thực nghiệm trên Inconel.
- Điểm đọc vòng rộng: PDF tr. 1, 6, 20, 32. Tổng: 44 trang (TB 2149.9 ký tự/trang).

### 083. E04_2025_Physics_Informed_ML_Microstructure_Metal_AM_arXiv2505.01424.pdf
- [Mở PDF – trang 1](../11_ai_llm_am_process_quality/E04_2025_Physics_Informed_ML_Microstructure_Metal_AM_arXiv2505.01424.pdf#page=1) · Đường dẫn: `11_ai_llm_am_process_quality/E04_2025_Physics_Informed_ML_Microstructure_Metal_AM_arXiv2505.01424.pdf`
- Nhóm phân loại: `11/04` · Mức kiểm chứng: `TỔNG QUAN`. Tổng quan 36 trang (Rutgers Univ., 2025) về mô hình hóa tính toán, dữ liệu và ML tích hợp vật lý (PIML) dự đoán vi cấu trúc hạt trong in 3D kim loại (LPBF/DED).
- Điểm đọc vòng rộng: PDF tr. 1, 6, 22. Tổng: 36 trang (TB 3084.5 ký tự/trang).

### 084. E05_2020_NASA_20200004310_Deep_Learning_InSitu_LPBF_Process_Geometries.pdf
- [Mở PDF – trang 1](../11_ai_llm_am_process_quality/E05_2020_NASA_20200004310_Deep_Learning_InSitu_LPBF_Process_Geometries.pdf#page=1) · Đường dẫn: `11_ai_llm_am_process_quality/E05_2020_NASA_20200004310_Deep_Learning_InSitu_LPBF_Process_Geometries.pdf`
- Nhóm phân loại: `11` · Mức kiểm chứng: `RIG TEST + AI / SURROGATE BENCHMARK`. Bộ 39 slide trình bày của NASA Langley (2020): dùng Deep Learning kết hợp chụp X-quang siêu nhanh (ultrafast X-ray imaging) theo dõi động học hố hơi/keyhole tại chỗ trong LPBF hướng tới chứng nhận hàng không.
- Điểm đọc vòng rộng: PDF tr. 1, 5, 38. Tổng: 39 trang (TB 437.6 ký tự/trang).

### 085. 2004_Epstein_Millimeter_Scale_MEMS_Gas_Turbine_Engines.pdf
- [Mở PDF – trang 1](../01_fundamentals_overview_cycle/2004_Epstein_Millimeter_Scale_MEMS_Gas_Turbine_Engines.pdf#page=1) · Đường dẫn: `01_fundamentals_overview_cycle/2004_Epstein_Millimeter_Scale_MEMS_Gas_Turbine_Engines.pdf`
- Nhóm phân loại: `01/05` · Mức kiểm chứng: `TỔNG QUAN + 0D/1D / GIẢI TÍCH + RIG TEST`. Công trình kinh điển của A. H. Epstein (MIT, *ASME JEGTP* 2004): phân tích quy luật thu nhỏ vi tuốc-bin khí (Re thấp, dị hướng nhiệt, tỷ số công suất/thể tích, ổ khí tốc độ cao và động lực học rotor Jeffcott trên bệ thử MIT). *(LƯU Ý: font Symbol làm trích xuất text đổi `µm` thành `mm` — đã kiểm ảnh PNG tr. 12).*
- Điểm đọc vòng rộng: PDF tr. 1, 2, 12, 21. Tổng: 22 trang (TB 6252.0 ký tự/trang).

### 086. 2007_Benini_Giacometti_Design_Manufacturing_Operation_Small_Turbojet.pdf
- [Mở PDF – trang 1](../01_fundamentals_overview_cycle/2007_Benini_Giacometti_Design_Manufacturing_Operation_Small_Turbojet.pdf#page=1) · Đường dẫn: `01_fundamentals_overview_cycle/2007_Benini_Giacometti_Design_Manufacturing_Operation_Small_Turbojet.pdf`
- Nhóm phân loại: `01/03/08` · Mức kiểm chứng: `0D/1D / GIẢI TÍCH + CFD/FEA + ENGINE HOT-FIRE`. Thiết kế, chế tạo và vận hành thực tế >500 giờ turbojet nghiên cứu 200 N (ĐH Padova, *Applied Energy* 2007): máy nén ly tâm PR 2,66 @ 60.000 rpm, buồng đốt khuyên dòng thẳng ống bay hơi (không đóng cặn), tuốc-bin hướng trục 1 tầng TIT 950 K.
- Điểm đọc vòng rộng: PDF tr. 1, 5, 7, 12, 14. Tổng: 15 trang (TB 1822.1 ký tự/trang).

### 087. 2007_Verstraete_Numerical_Study_Heat_Transfer_Micro_Gas_Turbines.pdf
- [Mở PDF – trang 1](../01_fundamentals_overview_cycle/2007_Verstraete_Numerical_Study_Heat_Transfer_Micro_Gas_Turbines.pdf#page=1) · Đường dẫn: `01_fundamentals_overview_cycle/2007_Verstraete_Numerical_Study_Heat_Transfer_Micro_Gas_Turbines.pdf`
- Nhóm phân loại: `01/02/04` · Mức kiểm chứng: `CFD/FEA`. Nghiên cứu CHT 3D kinh điển của nhóm VKI (Verstraete, Alsalihi, Van den Braembussche, *ASME J. Turbomach.* 2007): định lượng truyền nhiệt nội bộ qua trục, khoang đĩa và stator trên MGT D = 10–40 mm; chèn khe cách nhiệt 2 mm trong stator cắt 60% dòng nhiệt sang khuếch tán.
- Điểm đọc vòng rộng: PDF tr. 1, 4, 5, 6, 7. Tổng: 7 trang (TB 5319.4 ký tự/trang).

### 088. 2015_Verstraete_Bowkett_Impact_Heat_Transfer_Performance_Micro_Gas_Turbines.pdf
- [Mở PDF – trang 1](../01_fundamentals_overview_cycle/2015_Verstraete_Bowkett_Impact_Heat_Transfer_Performance_Micro_Gas_Turbines.pdf#page=1) · Đường dẫn: `01_fundamentals_overview_cycle/2015_Verstraete_Bowkett_Impact_Heat_Transfer_Performance_Micro_Gas_Turbines.pdf`
- Nhóm phân loại: `01/04` · Mức kiểm chứng: `0D/1D / GIẢI TÍCH + MÔ PHỎNG`. Mạng nhiệt tập trung 1D (ĐH Sydney, *Applied Energy* 2015) so sánh ảnh hưởng truyền nhiệt theo kích thước, độ dẫn nhiệt vật liệu và kiến trúc bố trí (monorotor vs đặt buồng đốt giữa nén và tuốc-bin) trên MGT cỡ 1,1 kW.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 3, 4, 5. Tổng: 5 trang (TB 6415.2 ký tự/trang).

### 089. 2024_Lee_KARI_Integrated_Analysis_Model_Secondary_Flow_Micro_Turbojet.pdf
- [Mở PDF – trang 1](../01_fundamentals_overview_cycle/2024_Lee_KARI_Integrated_Analysis_Model_Secondary_Flow_Micro_Turbojet.pdf#page=1) · Đường dẫn: `01_fundamentals_overview_cycle/2024_Lee_KARI_Integrated_Analysis_Model_Secondary_Flow_Micro_Turbojet.pdf`
- Nhóm phân loại: `01/05` · Mức kiểm chứng: `CFD/FEA + ENGINE HOT-FIRE`. Mô hình CFD 3D tích hợp toàn động cơ JetCat P300-RX (KARI, *Applied Sciences* 2024, 14,5M ô; trích khí thứ cấp 3% và EDM 90%, **loại trừ mạch bôi trơn 5% dầu của phần cứng**) đối chiếu chạy nổ mặt đất & độ cao 0–3,0 km: lực đẩy/PR/lưu lượng khí sai <5%, còn EGT (>10% RPM thấp) và lưu lượng nhiên liệu/TSFC sai >5% trước khi hiệu chỉnh lưu lượng bôi trơn.
- Điểm đọc vòng rộng: PDF tr. 1, 3, 5, 8, 12, 16. Tổng: 18 trang (TB 2347.9 ký tự/trang).

### 090. 2025_Shehata_Schoen_Survey_Micro_Turbojet_Experimentation_Sensors.pdf
- [Mở PDF – trang 1](../01_fundamentals_overview_cycle/2025_Shehata_Schoen_Survey_Micro_Turbojet_Experimentation_Sensors.pdf#page=1) · Đường dẫn: `01_fundamentals_overview_cycle/2025_Shehata_Schoen_Survey_Micro_Turbojet_Experimentation_Sensors.pdf`
- Nhóm phân loại: `01/06/07` · Mức kiểm chứng: `TỔNG QUAN`. Tổng quan 22 trang (*Machines* 2025) về hệ đo bệ thử micro-turbojet: cảm biến lực đẩy/RPM/EGT/áp suất, nhiễu EMI gần ECU, chuẩn hóa đo khí thải & thử nghiệm ECU dạng HIL, chỉ rõ các lỗ hổng thực nghiệm hiện tại.
- Điểm đọc vòng rộng: PDF tr. 1, 8, 10, 15, 18. Tổng: 22 trang (TB 3314.0 ký tự/trang).

### 091. 2010_Verstraete_Multidisciplinary_Optimization_Radial_Compressor_MGT.pdf
- [Mở PDF – trang 1](../02_compressor_diffuser/2010_Verstraete_Multidisciplinary_Optimization_Radial_Compressor_MGT.pdf#page=1) · Đường dẫn: `02_compressor_diffuser/2010_Verstraete_Multidisciplinary_Optimization_Radial_Compressor_MGT.pdf`
- Nhóm phân loại: `02/09` · Mức kiểm chứng: `CFD/FEA + AI / SURROGATE BENCHMARK`. Tối ưu đa ngành đồng thời khí động–ứng suất ly tâm bằng GA + ANN + TRAF3D + FEA (VKI, *ASME J. Turbomach.* 2010) cho bánh nén ly tâm 20 mm (7+7 cánh): hạ ứng suất cực đại 749→367 MPa với suy giảm hiệu suất rất nhỏ.
- Điểm đọc vòng rộng: PDF tr. 1, 3, 4, 5, 7. Tổng: 7 trang (TB 4427.4 ký tự/trang).

### 092. 2016_Xiang_KJ66_Micro_GT_Compressor_Steady_Unsteady_RANS.pdf
- [Mở PDF – trang 1](../02_compressor_diffuser/2016_Xiang_KJ66_Micro_GT_Compressor_Steady_Unsteady_RANS.pdf#page=1) · Đường dẫn: `02_compressor_diffuser/2016_Xiang_KJ66_Micro_GT_Compressor_Steady_Unsteady_RANS.pdf`
- Nhóm phân loại: `02` · Mức kiểm chứng: `CFD/FEA`. Nghiên cứu CFD RANS ổn định (mixing plane) và không ổn định (sliding mesh) tầng máy nén KJ-66 (80k–117k rpm, NTU Singapore, *IMechE Part G* 2016) đối chiếu bản đồ thực nghiệm Murray; bỏ qua khe hở đỉnh cánh và truyền nhiệt.
- Điểm đọc vòng rộng: PDF tr. 1, 3, 5, 7, 12. Tổng: 14 trang (TB 2928.5 ký tự/trang).

### 093. 2008_Choi_Ignition_Combustion_Slinger_Combustor.pdf
- [Mở PDF – trang 1](../03_combustor_fuel_injection/2008_Choi_Ignition_Combustion_Slinger_Combustor.pdf#page=1) · Đường dẫn: `03_combustor_fuel_injection/2008_Choi_Ignition_Combustion_Slinger_Combustor.pdf`
- Nhóm phân loại: `03` · Mức kiểm chứng: `RIG TEST`. Thực nghiệm đánh lửa, phun PDPA và cháy dầu hỏa trên buồng đốt slinger tại bệ thử KARI (Hàn Quốc, *JMST* 2008, đến 35.000 rpm, 3,5 bar): hiệu suất cháy 99,6%, PF 15%, profile factor 3%, tổn thất áp suất 4,3%. *(LƯU Ý: font Symbol làm OCR sai `µm` tr. 6 — đã kiểm ảnh PNG).*
- Điểm đọc vòng rộng: PDF tr. 1, 2, 3, 6. Tổng: 7 trang (TB 2987.9 ký tự/trang).

### 094. 2010_Choi_Spray_Characteristics_Rotating_Fuel_Injection_MicroJet.pdf
- [Mở PDF – trang 1](../03_combustor_fuel_injection/2010_Choi_Spray_Characteristics_Rotating_Fuel_Injection_MicroJet.pdf#page=1) · Đường dẫn: `03_combustor_fuel_injection/2010_Choi_Spray_Characteristics_Rotating_Fuel_Injection_MicroJet.pdf`
- Nhóm phân loại: `03` · Mức kiểm chứng: `RIG TEST`. Đo PDPA 111 điểm & chụp ảnh tốc độ cao đặc tính phun sương (bằng nước) cho vòi phun quay slinger D=40 mm (3 cỡ lỗ 0,5/1,5/2,2 mm) tới 40.000 rpm (*JMST* 2010): đạt SMD <60 µm khi vận tốc vành ≥73,3 m/s.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 3, 6, 7. Tổng: 8 trang (TB 3430.6 ký tự/trang).

### 095. 2021_Adamou_Design_Simulation_Validation_AM_HighTemp_Combustor_MGT.pdf
- [Mở PDF – trang 2](../03_combustor_fuel_injection/2021_Adamou_Design_Simulation_Validation_AM_HighTemp_Combustor_MGT.pdf#page=2) · Đường dẫn: `03_combustor_fuel_injection/2021_Adamou_Design_Simulation_Validation_AM_HighTemp_Combustor_MGT.pdf`
- Nhóm phân loại: `03/08` · Mức kiểm chứng: `CFD/FEA + RIG TEST`. Thiết kế, mô phỏng CFD cháy và xác thực bệ thử cho buồng đốt ống nhiệt độ cao in LPBF Inconel 625 tích hợp swirler côn, phun trong cánh và gân làm mát mặt lưng cho MGT 10 kW chạy khí mêtan (ĐH Bath / HiETA, *ECM* 2021).
- Điểm đọc vòng rộng: PDF tr. 1, 2, 4, 6, 9, 13, 16. Tổng: 17 trang (TB 4427.8 ký tự/trang).

### 096. 2021_Dubey_Reverse_Flow_Slinger_Combustor_JetA1_Methanol.pdf
- [Mở PDF – trang 1](../03_combustor_fuel_injection/2021_Dubey_Reverse_Flow_Slinger_Combustor_JetA1_Methanol.pdf#page=1) · Đường dẫn: `03_combustor_fuel_injection/2021_Dubey_Reverse_Flow_Slinger_Combustor_JetA1_Methanol.pdf`
- Nhóm phân loại: `03` · Mức kiểm chứng: `RIG TEST`. Thử nghiệm phòng thí nghiệm (1 atm, 0,02 kg/s) buồng đốt slinger dòng ngược (RFS) với Jet A-1 và methanol (IIT Kanpur, *ASME JEGTP* 2021): ổn định siêu nghèo $\phi_{\text{LBO}} \approx 0,1$, NOx thấp nhưng hiệu suất cháy Jet A-1 chỉ ~55% do số Weber thấp.
- Điểm đọc vòng rộng: PDF tr. 1, 4, 6, 8, 9, 10. Tổng: 11 trang (TB 5985.0 ký tự/trang).

### 097. 2022_Adamou_Experimental_Performance_Emissions_AM_Combustors_MGT.pdf
- [Mở PDF – trang 1](../03_combustor_fuel_injection/2022_Adamou_Experimental_Performance_Emissions_AM_Combustors_MGT.pdf#page=1) · Đường dẫn: `03_combustor_fuel_injection/2022_Adamou_Experimental_Performance_Emissions_AM_Combustors_MGT.pdf`
- Nhóm phân loại: `03/08` · Mức kiểm chứng: `RIG TEST + 0D/1D / GIẢI TÍCH`. Đo thực nghiệm toàn tỷ lệ 10 cấu hình buồng đốt in 3D kim loại (bản thảo *IJER* 2022, tên tệp gốc bị cắt ngắn đã chuẩn hóa đủ sau kiểm ảnh PNG) ở 4 bar, 500–700 °C với khí G20 mêtan: loại trừ cấu trúc lattice trong cánh và chứng minh ưu điểm đánh lửa ở toàn lưu lượng gió của phun ngược dòng trên gân làm mát.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 3, 9, 11, 12. Tổng: 16 trang (TB 3576.0 ký tự/trang).

### 098. 2024_Zhang_Numerical_Biomimetic_Evaporation_Tube_Micro_Turbine.pdf
- [Mở PDF – trang 2](../03_combustor_fuel_injection/2024_Zhang_Numerical_Biomimetic_Evaporation_Tube_Micro_Turbine.pdf#page=2) · Đường dẫn: `03_combustor_fuel_injection/2024_Zhang_Numerical_Biomimetic_Evaporation_Tube_Micro_Turbine.pdf`
- Nhóm phân loại: `03/08` · Mức kiểm chứng: `CFD/FEA`. Mô phỏng CFD (Fluent DPM + trực giao) ống bay hơi đơn 60 × 6 mm chèn tấm tổ ong sinh học (*iScience* 2024): tăng tỷ lệ bay hơi 2,09%→41,74% và giảm SMD 68,3→29,9 µm, nhưng gây cản dòng giảm lưu lượng khí 3,44→2,34 g/s (tác giả ghi 30,8%, tính lại 32,0%). *(LƯU Ý: font Symbol làm OCR đọc nhầm `µm` thành `mm` tr. 5 — đã kiểm ảnh PNG).*
- Điểm đọc vòng rộng: PDF tr. 1, 2, 5, 11, 12, 15. Tổng: 16 trang (TB 3849.1 ký tự/trang).

### 099. 2026_Zhou_Structural_Optimization_Evaporator_Tube_GA_Micro_Turbojet.pdf
- [Mở PDF – trang 1](../03_combustor_fuel_injection/2026_Zhou_Structural_Optimization_Evaporator_Tube_GA_Micro_Turbojet.pdf#page=1) · Đường dẫn: `03_combustor_fuel_injection/2026_Zhou_Structural_Optimization_Evaporator_Tube_GA_Micro_Turbojet.pdf`
- Nhóm phân loại: `03/09` · Mức kiểm chứng: `CFD/FEA + MÔ PHỎNG`. Tối ưu đa mục tiêu bằng thuật toán di truyền (GA) + CFD cho ống bay hơi micro-turbojet (ĐH Quảng Tây, *Applied Sciences* 2026): báo cáo ID 2,6 mm, 8 lỗ 0,8 mm giảm d50 18,3%, tăng $\eta_c$ 7,6%, giảm $T_{\max}$ 12,4%. *(CẢNH BÁO MÂU THUẪN NỘI TẠI: tr. 7 & 12 ghi dải ràng buộc `8–12 mm`, tỷ số diện tích lỗ/ống lệch ~7×, Hình 8 tr. 13 in `19,20/18,70` lệch 10× văn bản `192/187 kPa`, và Mục 4.2 nêu thử bệ nhưng Kết luận tr. 30 nói thử vật lý là việc tương lai — đã kiểm PNG tr. 13).*
- Điểm đọc vòng rộng: PDF tr. 1, 3, 7, 11, 12, 13, 30. Tổng: 32 trang (TB 2640.6 ký tự/trang).

### 100. 2022_Dong_Process_Optimization_SEBM_Inconel_718.pdf
- [Mở PDF – trang 1](../04_turbine_hot_section_materials/2022_Dong_Process_Optimization_SEBM_Inconel_718.pdf#page=1) · Đường dẫn: `04_turbine_hot_section_materials/2022_Dong_Process_Optimization_SEBM_Inconel_718.pdf`
- Nhóm phân loại: `04/11` · Mức kiểm chứng: `RIG TEST + AI / SURROGATE BENCHMARK`. Tối ưu cửa sổ công nghệ in **SEBM** (nóng chảy chùm tia điện tử chân không, preheat 900 °C — **KHÔNG phải LPBF**) cho Inconel 718 trên 63 mẫu thực nghiệm + mô hình GPR/SVR (*MSAM* 2022): mật độ >99,5%, kéo nhiệt độ phòng P2 đạt UTS 1.270 MPa / giãn dài 34%, phân tích tác hại pha Laves/δ.
- Điểm đọc vòng rộng: PDF tr. 1, 3, 6, 9, 10, 13. Tổng: 16 trang (TB 3572.8 ký tự/trang).

### 101. 2025_Loir_VKI_MDO_Mixed_Flow_Turbine_Additive_Manufacturing.pdf
- [Mở PDF – trang 1](../04_turbine_hot_section_materials/2025_Loir_VKI_MDO_Mixed_Flow_Turbine_Additive_Manufacturing.pdf#page=1) · Đường dẫn: `04_turbine_hot_section_materials/2025_Loir_VKI_MDO_Mixed_Flow_Turbine_Additive_Manufacturing.pdf`
- Nhóm phân loại: `04/08` · Mức kiểm chứng: `CFD/FEA`. Tối ưu đa ngành adjoint rời rạc (VKI, *IJTPP* 2025) cho tuốc-bin dòng hỗn hợp IN718 ràng buộc in LPBF không giá đỡ góc treo 55° & cắt vát mép thoát: tăng $\eta_{\text{is,tt}}$ 87,33%→89,61% và giảm ứng suất cực đại 861,3→696,3 MPa.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 7, 9, 11, 16, 17. Tổng: 19 trang (TB 2427.4 ký tự/trang).

### 102. 2013_Xia_Windmill_Starting_Characteristics_MTE_D_Micro_Turbine.pdf
- [Mở PDF – trang 1](../06_fadec_control_starting_diagnostics/2013_Xia_Windmill_Starting_Characteristics_MTE_D_Micro_Turbine.pdf#page=1) · Đường dẫn: `06_fadec_control_starting_diagnostics/2013_Xia_Windmill_Starting_Characteristics_MTE_D_Micro_Turbine.pdf`
- Nhóm phân loại: `06/01` · Mức kiểm chứng: `ENGINE HOT-FIRE + CFD/FEA`. Thực nghiệm bệ thổi gió + CFD 3D và tối ưu luật FADEC khởi động quay tự do (windmill start) cho micro-turbojet MTE-D (D=12 cm, NUAA, *CJA* 2013): xác định bao đánh lửa propan/dầu hỏa và rút ngắn toàn bộ khởi động lên 80% N còn 35,6 s.
- Điểm đọc vòng rộng: PDF tr. 1, 4, 5, 7, 9. Tổng: 10 trang (TB 3860.1 ký tự/trang).

### 103. 2021_Xiong_Digital_Twin_AeroEngine_Intelligent_Predictive_Maintenance.pdf
- [Mở PDF – trang 1](../06_fadec_control_starting_diagnostics/2021_Xiong_Digital_Twin_AeroEngine_Intelligent_Predictive_Maintenance.pdf#page=1) · Đường dẫn: `06_fadec_control_starting_diagnostics/2021_Xiong_Digital_Twin_AeroEngine_Intelligent_Predictive_Maintenance.pdf`
- Nhóm phân loại: `06/09` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK`. Khung bảo trì dự đoán hướng bản sao số ẩn (IDT) + lọc Savitzky-Golay + LSTM dự đoán HI (Bảng 3 tr. 9: 80% train đạt RMSE 0,0365, $R^2=0,9980$) & tuổi thọ còn lại RUL (*IJAMT* 2021, Hình 10 tr. 9: RUL RMSE = 13,12), kiểm thử trên tập dữ liệu mô phỏng turbofan dân dụng NASA C-MAPSS.
- Điểm đọc vòng rộng: PDF tr. 1, 3, 6, 9, 10. Tổng: 11 trang (TB 3659.6 ký tự/trang).

### 104. 2022_Fozo_Andoga_Advanced_Control_Electric_Fuel_Oil_Pump_Small_Turbojet.pdf
- [Mở PDF – trang 1](../06_fadec_control_starting_diagnostics/2022_Fozo_Andoga_Advanced_Control_Electric_Fuel_Oil_Pump_Small_Turbojet.pdf#page=1) · Đường dẫn: `06_fadec_control_starting_diagnostics/2022_Fozo_Andoga_Advanced_Control_Electric_Fuel_Oil_Pump_Small_Turbojet.pdf`
- Nhóm phân loại: `06/03` · Mức kiểm chứng: `MÔ PHỎNG + RIG TEST + ENGINE HOT-FIRE`. Mô hình phi tuyến bơm nhiên liệu–dầu điện BLDC và kiểm chứng thực nghiệm 3 bộ điều khiển (Nghịch đảo, PID, Fuzzy-PID 5 luật) trên bệ thử vòi phun riêng (Bảng 3 tr. 13) và động cơ iSTC-21v chạy nổ thật (Mục 4.2 tr. 14 & Bảng 5 tr. 16 — lưu ý tác giả chú thích nhầm tiêu đề Bảng 5; TU Košice, *Aerospace* 2022).
- Điểm đọc vòng rộng: PDF tr. 1, 6, 7, 12, 13, 14, 16. Tổng: 18 trang (TB 2422.6 ký tự/trang).

### 105. 2023_Hu_Digital_Twin_Gas_Turbine_Performance_Fault_Warning.pdf
- [Mở PDF – trang 1](../06_fadec_control_starting_diagnostics/2023_Hu_Digital_Twin_Gas_Turbine_Performance_Fault_Warning.pdf#page=1) · Đường dẫn: `06_fadec_control_starting_diagnostics/2023_Hu_Digital_Twin_Gas_Turbine_Performance_Fault_Warning.pdf`
- Nhóm phân loại: `06/09` · Mức kiểm chứng: `MÔ PHỎNG + ENGINE HOT-FIRE`. Bản sao số đường khí có mô-đun sai số rotor (<1 s, sai số <±2%) + tự học ngưỡng cảnh báo KDE (*CJA* 2023), kiểm chứng trên 2 tổ máy thật LM2500+ phát hiện sớm bám bẩn HPT và gãy mép thoát cánh tuốc-bin (xác minh nội soi).
- Điểm đọc vòng rộng: PDF tr. 1, 14, 18, 19, 20, 21. Tổng: 22 trang (TB 3103.4 ký tự/trang).

### 106. 1973_Kidd_SAE_730364_Turbine_Powerplants_Missiles_Cost_Improvement.pdf
- [Mở PDF – trang 1](../08_expendable_lowcost_additive_trends/1973_Kidd_SAE_730364_Turbine_Powerplants_Missiles_Cost_Improvement.pdf#page=1) · Đường dẫn: `08_expendable_lowcost_additive_trends/1973_Kidd_SAE_730364_Turbine_Powerplants_Missiles_Cost_Improvement.pdf`
- Nhóm phân loại: `08/01/04` · Mức kiểm chứng: `TỔNG QUAN + 0D/1D / GIẢI TÍCH`. Bài báo kinh điển của Teledyne CAE (*SAE 730364*, 1973) phân tích thiết kế (600 lb @ SL Mach 0,85 / 90 °F, nặng 100 lb, PR 4,86, SFC 1,58), cấu trúc chi phí, đúc mẫu chảy liền khối (17-4PH as-cast, IN-100) và 10 nguyên tắc thiết kế động cơ turbojet tên lửa giá rẻ J402-CA-400 (Harpoon); không công bố dữ liệu chạy nổ J402 mới. *(Đã đối chiếu ảnh PNG tr. 1, 2, 8).*
- Điểm đọc vòng rộng: PDF tr. 1, 2, 3, 6, 7. Tổng: 8 trang (TB 1623.8 ký tự/trang).

### 107. 1981_Barbeau_ASME_81_GT_205_Small_LowCost_Turbojet_Short_Life.pdf
- [Mở PDF – trang 1](../08_expendable_lowcost_additive_trends/1981_Barbeau_ASME_81_GT_205_Small_LowCost_Turbojet_Short_Life.pdf#page=1) · Đường dẫn: `08_expendable_lowcost_additive_trends/1981_Barbeau_ASME_81_GT_205_Small_LowCost_Turbojet_Short_Life.pdf`
- Nhóm phân loại: `08/01/05/07` · Mức kiểm chứng: `ENGINE HOT-FIRE`. Tổng kết 5 năm triển khai thực chiến họ J402-CA-400 (400–1.200 lbf, Teledyne CAE, *ASME 81-GT-205*, 1981): thử nghiệm méo cửa hút $KD_2$, khắc phục sự cố trượt ổ chặn bôi mỡ khi khởi động lạnh bằng bầu dầu kín 65 cc, độ tin cậy bay 97,7–99,2% và nâng cấp cánh tuốc-bin IN-100/SX. *(Đã đối chiếu ảnh PNG tr. 1, 12).*
- Điểm đọc vòng rộng: PDF tr. 1, 2, 3, 6, 7, 12. Tổng: 13 trang (TB 3880.7 ký tự/trang).

### 108. 1987_Jones_AIAA_87_2140_GEMJET_Small_LowCost_Expendable_Turbojet.pdf
- [Mở PDF – trang 1](../08_expendable_lowcost_additive_trends/1987_Jones_AIAA_87_2140_GEMJET_Small_LowCost_Expendable_Turbojet.pdf#page=1) · Đường dẫn: `08_expendable_lowcost_additive_trends/1987_Jones_AIAA_87_2140_GEMJET_Small_LowCost_Expendable_Turbojet.pdf`
- Nhóm phân loại: `08/01/04` · Mức kiểm chứng: `ENGINE HOT-FIRE + RIG TEST`. Thiết kế tối giản giá siêu rẻ và chạy nổ bệ thử động cơ tiêu hao GEMJET (D=6 in, 13,5 lb, 40–44 lbf, monorotor đúc IN 713LC, Sundstrand Turbomach, *AIAA-87-2140*, 1987; lưu ý Bảng 4 tr. 12 so sánh giá ở sản lượng 2.500/năm vs 50/năm của APU G-10 và chưa gồm điện tử điều khiển). *(Bản scan có nhiễu OCR, tr. 7 thiếu chữ OCR — đã kiểm trực tiếp bằng ảnh PNG tr. 1, 7, 12).*
- Điểm đọc vòng rộng: PDF tr. 1, 2, 4, 7, 12, 13. Tổng: 13 trang (TB 2827.2 ký tự/trang).

### 109. 2008_Rideau_AIAA_2008_4590_Microturbo_TR60_TR40_Bypass_Turbojet.pdf
- [Mở PDF – trang 1](../08_expendable_lowcost_additive_trends/2008_Rideau_AIAA_2008_4590_Microturbo_TR60_TR40_Bypass_Turbojet.pdf#page=1) · Đường dẫn: `08_expendable_lowcost_additive_trends/2008_Rideau_AIAA_2008_4590_Microturbo_TR60_TR40_Bypass_Turbojet.pdf`
- Nhóm phân loại: `08/01/06` · Mức kiểm chứng: `ENGINE HOT-FIRE + RIG TEST`. Kinh nghiệm công nghiệp 30 năm của Microturbo SA (*AIAA 2008-4590*): họ TR60 (>3.700 chiếc, 20 chi tiết chính), động cơ thuần điện TR40 (bơm BLDC 270 VDC, >200 lần windmill start tới 20.000 ft Mach 0,9, méo $DC_{60} < -1,2$) và lộ trình bypass 2 trục gọn.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 4, 9, 11, 14, 16. Tổng: 16 trang (TB 2072.4 ký tự/trang).

### 110. 2017_Han_Additive_Design_Manufacturing_Jet_Engine_Parts.pdf
- [Mở PDF – trang 1](../08_expendable_lowcost_additive_trends/2017_Han_Additive_Design_Manufacturing_Jet_Engine_Parts.pdf#page=1) · Đường dẫn: `08_expendable_lowcost_additive_trends/2017_Han_Additive_Design_Manufacturing_Jet_Engine_Parts.pdf`
- Nhóm phân loại: `08/04` · Mức kiểm chứng: `TỔNG QUAN`. Bài luận ngắn 5 trang (*Engineering* 2017) phân biệt Thiết kế Bồi đắp (AD) với DfAM cho động cơ phản lực: cấu trúc rỗng hình cầu tự đỡ, kênh làm mát vi mô và thách thức tiêu chuẩn khả phi.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 3, 4. Tổng: 5 trang (TB 3809.8 ký tự/trang).

### 111. 2018_Yang_Zhao_AM_Enabled_Part_Count_Reduction_Lifecycle.pdf
- [Mở PDF – trang 1](../08_expendable_lowcost_additive_trends/2018_Yang_Zhao_AM_Enabled_Part_Count_Reduction_Lifecycle.pdf#page=1) · Đường dẫn: `08_expendable_lowcost_additive_trends/2018_Yang_Zhao_AM_Enabled_Part_Count_Reduction_Lifecycle.pdf`
- Nhóm phân loại: `08` · Mức kiểm chứng: `TỔNG QUAN`. Khung phương pháp khái niệm giảm số lượng chi tiết bằng AM theo góc nhìn vòng đời (McGill Univ., *ASME J. Mech. Des.* 2018): 7 luật khả thi R1–R7, 3 nguyên lý ưu tiên và quy trình sàng lọc–tinh chỉnh 2 cấp (không có phương trình giải tích 0D/1D; minh họa định tính trên cụm cổ lái xe máy).
- Điểm đọc vòng rộng: PDF tr. 1, 2, 7, 10, 11. Tổng: 12 trang (TB 6661.2 ký tự/trang).

### 112. 2009_Samad_Kim_Surrogate_Based_Optimization_Turbomachinery.pdf
- [Mở PDF – trang 1](../09_ai_turbomachinery_performance/2009_Samad_Kim_Surrogate_Based_Optimization_Turbomachinery.pdf#page=1) · Đường dẫn: `09_ai_turbomachinery_performance/2009_Samad_Kim_Surrogate_Based_Optimization_Turbomachinery.pdf`
- Nhóm phân loại: `09/02` · Mức kiểm chứng: `TỔNG QUAN`. Tổng quan kinh điển (*IJFMS* 2009) về tối ưu khí động cánh turbomachinery bằng mô hình đại diện (RSA, Kriging, RBNN, tổ hợp đa surrogate PBA) kết hợp RANS và tối ưu đa mục tiêu Pareto.
- Điểm đọc vòng rộng: PDF tr. 1, 2, 6. Tổng: 10 trang (TB 4750.4 ký tự/trang).

### 113. 2022_Hammond_Montomoli_ML_Methods_CFD_Turbomachinery_Review.pdf
- [Mở PDF – trang 1](../09_ai_turbomachinery_performance/2022_Hammond_Montomoli_ML_Methods_CFD_Turbomachinery_Review.pdf#page=1) · Đường dẫn: `09_ai_turbomachinery_performance/2022_Hammond_Montomoli_ML_Methods_CFD_Turbomachinery_Review.pdf`
- Nhóm phân loại: `09/02/04` · Mức kiểm chứng: `TỔNG QUAN`. Tổng quan toàn diện (*IJTPP* 2022, Imperial College / Alan Turing / Baker Hughes) về ML trong CFD turbomachinery: cải tiến mô hình rối RANS từ DNS/LES, tăng tốc giải số, định lượng bất định nhận thức (UQ) và đa độ tin cậy Co-Kriging/PINN.
- Điểm đọc vòng rộng: PDF tr. 1, 3, 9, 14, 15, 18. Tổng: 24 trang (TB 3803.5 ký tự/trang).

### 114. 2026_Fang_AI_Gas_Turbine_Combustor_Design_Review.pdf
- [Mở PDF – trang 1](../09_ai_turbomachinery_performance/2026_Fang_AI_Gas_Turbine_Combustor_Design_Review.pdf#page=1) · Đường dẫn: `09_ai_turbomachinery_performance/2026_Fang_AI_Gas_Turbine_Combustor_Design_Review.pdf`
- Nhóm phân loại: `09/03/10` · Mức kiểm chứng: `TỔNG QUAN`. Tổng quan hệ thống 34 trang (*Energies* 2026, Dongfang Turbine & ĐH Chiết Giang) về AI trong thiết kế buồng đốt tuốc-bin khí (2015–2026) trên 6 hướng ứng dụng, kèm đánh giá giới hạn thực thi vs độ chính xác vật lý của LLM/Agent (Bảng 1).
- Điểm đọc vòng rộng: PDF tr. 1, 4, 6, 8, 12, 26. Tổng: 34 trang (TB 4031.2 ký tự/trang).

### 115. 2026_Hu_PINN_Active_Learning_3mm_Micro_Turbine_Blade.pdf
- [Mở PDF – trang 1](../09_ai_turbomachinery_performance/2026_Hu_PINN_Active_Learning_3mm_Micro_Turbine_Blade.pdf#page=1) · Đường dẫn: `09_ai_turbomachinery_performance/2026_Hu_PINN_Active_Learning_3mm_Micro_Turbine_Blade.pdf`
- Nhóm phân loại: `09/04` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + CFD/FEA + RIG TEST`. Tối ưu biên dạng cánh tuốc-bin siêu nhỏ đường kính 3 mm (22 biến ràng buộc micro-EDM, Ti6Al4V+TiBw) dùng PINN + Học chủ động 2 tầng + NSGA-II và kiểm chứng thử khí nén 0,2 MPa (HIT, *Aerospace* 2026): tăng 38,6% RPM, giữ 75,1% lực đẩy.
- Điểm đọc vòng rộng: PDF tr. 1, 4, 16, 20, 29. Tổng: 31 trang (TB 2687.1 ký tự/trang).

### 116. 2024_Makatura_MIT_LLMs_Design_Manufacturing_Pipeline_Part1.pdf
- [Mở PDF – trang 1](../10_llm_agents_cad_cfd_mdo/2024_Makatura_MIT_LLMs_Design_Manufacturing_Pipeline_Part1.pdf#page=1) · Đường dẫn: `10_llm_agents_cad_cfd_mdo/2024_Makatura_MIT_LLMs_Design_Manufacturing_Pipeline_Part1.pdf`
- Nhóm phân loại: `10/08` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK`. Khảo sát thực nghiệm 129 trang của MIT (*Harvard Data Science Review* 2024) về năng lực và giới hạn cốt lõi (Bảng 1: C.1–C.3, L.1–L.4, D.1–D.2) của GPT-4 xuyên suốt 5 công đoạn chuỗi thiết kế–chế tạo tính toán (CDaM).
- Điểm đọc vòng rộng: PDF tr. 1, 3, 10, 11, 12, 46, 62, 63. Tổng: 129 trang (TB 2252.1 ký tự/trang).

### 117. 2023_Liu_Review_ML_Process_Performance_Optimization_LPBF.pdf
- [Mở PDF – trang 1](../11_ai_llm_am_process_quality/2023_Liu_Review_ML_Process_Performance_Optimization_LPBF.pdf#page=1) · Đường dẫn: `11_ai_llm_am_process_quality/2023_Liu_Review_ML_Process_Performance_Optimization_LPBF.pdf`
- Nhóm phân loại: `11/08` · Mức kiểm chứng: `TỔNG QUAN`. Tổng quan 27 trang (Auburn Univ., *J. Intell. Manuf.* 2023) phân loại 89 ứng dụng ML tối ưu quy trình–cấu trúc–cơ tính LPBF thành 3 nhóm (Interpretable/Conventional/Deep ML, Bảng 5), có tổng hợp nghiên cứu Inconel 718 và khuyến nghị chuẩn hóa dữ liệu.
- Điểm đọc vòng rộng: PDF tr. 1, 4, 6, 8, 23, 24. Tổng: 27 trang (TB 4212.4 ký tự/trang).

### 118. 2025_Jadhav_CMU_LLM_3D_Print_Monitor_Control.pdf
- [Mở PDF – trang 1](../11_ai_llm_am_process_quality/2025_Jadhav_CMU_LLM_3D_Print_Monitor_Control.pdf#page=1) · Đường dẫn: `11_ai_llm_am_process_quality/2025_Jadhav_CMU_LLM_3D_Print_Monitor_Control.pdf`
- Nhóm phân loại: `11/10` · Mức kiểm chứng: `AI / SURROGATE BENCHMARK + RIG TEST`. LLM-3D Print (CMU, *Additive Manufacturing* 2025): hệ đa tác tử VLM/LLM không fine-tune giám sát ảnh và chỉnh tham số in trực tuyến qua Klipper trên máy in nhựa **MEX/FDM** (chặn ghi đè G-code, nâng độ bền nén 1,34×–5,06× — lưu ý **không phải LPBF kim loại**).
- Điểm đọc vòng rộng: PDF tr. 1, 3, 5, 6, 9, 13. Tổng: 16 trang (TB 5935.8 ký tự/trang).
