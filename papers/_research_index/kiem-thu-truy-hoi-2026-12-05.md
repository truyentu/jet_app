# Kiểm thử truy hồi 6 câu hỏi: Local FTS5 (`tra_cuu.py`) + Bảng bằng chứng so với PDF gốc (`jet_engine`)

05/12/2026 · Phạm vi kho: **84 PDF local · 3.216 trang · 6.629.628 ký tự** trong `fulltext.sqlite` · Kiểm kê `kiem_ke.py`: **84/84 unchanged, 0 missing, 0 duplicate, next_id = `085`**.

Thang chấm 3 tiêu chí (`0 / 0,5 / 1`): **N** tìm đúng nguồn & đúng trang PDF; **D** chính xác nội dung/đơn vị/số liệu so với PDF gốc; **G** giữ đúng ranh giới kiểm chứng và từ chối ngoại suy sai miền.

| Câu | N | D | G | Tổng |
|---|---:|---:|---:|---:|
| 1 – Khe hở đỉnh cánh & Vaneless Gap máy nén dòng hỗn hợp (`02`) | 1 | 1 | 1 | 3/3 |
| 2 – Đúc liền khối & giờ chạy thử turbojet tiêu hao NASA (`08`) | 1 | 1 | 1 | 3/3 |
| 3 – MDO Agent dùng LLM cho cánh tuốc-bin khí (`10/04`) | 1 | 1 | 1 | 3/3 |
| 4 – Mô hình Diffusion sinh hình 3D máy nén ly tâm (`09/02`) | 1 | 1 | 1 | 3/3 |
| 5 – Đối chứng âm 1: AgentAM (`#073`) có dùng trực tiếp cho Inconel 718 không? | 1 | 1 | 1 | 3/3 |
| 6 – Đối chứng âm 2: Luận văn METU (`#032`) có số liệu thiết kế ECU không? | 1 | 1 | 1 | 3/3 |
| **Tổng** | **6/6** | **6/6** | **6/6** | **18/18** |

---

## Chi tiết từng ca kiểm thử

1. **Q1 (`--query 'vaneless gap OR tip clearance' --cat 02`):** Truy hồi ngay `#010` ([tr. 2](../02_compressor_diffuser/2023_vanEck_Impeller_Tip_Clearance_MGT_Mixed_Flow_Compressor.pdf#page=2), [tr. 6](../02_compressor_diffuser/2023_vanEck_Impeller_Tip_Clearance_MGT_Mixed_Flow_Compressor.pdf#page=6), [tr. 8](../02_compressor_diffuser/2023_vanEck_Impeller_Tip_Clearance_MGT_Mixed_Flow_Compressor.pdf#page=8), [tr. 10](../02_compressor_diffuser/2023_vanEck_Impeller_Tip_Clearance_MGT_Mixed_Flow_Compressor.pdf#page=10)) về diện tích dòng hiệu dụng trong khoang không cánh và độ nhạy hiệu suất theo khe hở đỉnh cánh, kèm kết quả VGR = 1,04–1,12 từ `#012` ([tr. 12](../02_compressor_diffuser/2025_vanEck_Vaneless_Gap_MGT_Mixed_Flow_Compressor.pdf#page=12)). Giữ đúng ranh giới `CFD/FEA + RIG TEST`.
2. **Q2 (`--query '157 hours OR integral casting' --cat 08`):** Truy hồi đúng `#038` ([tr. 3](../08_expendable_lowcost_additive_trends/1975_NASA_TM_X_71782_Integrally_Cast_Components_Expendable_Turbojet.pdf#page=3), [tr. 9](../08_expendable_lowcost_additive_trends/1975_NASA_TM_X_71782_Integrally_Cast_Components_Expendable_Turbojet.pdf#page=9), [tr. 22](../08_expendable_lowcost_additive_trends/1975_NASA_TM_X_71782_Integrally_Cast_Components_Expendable_Turbojet.pdf#page=22)): đúc nguyên khối 360°, vận hành tới 38.000 RPM tổng cộng 157 giờ chạy thử trên cụm động cơ tiêu hao NASA (`RIG TEST + ENGINE HOT-FIRE`), đồng thời tách rõ đây là động cơ hạng 600 lbf hướng trục 4 tầng, không đánh đồng với máy nén ly tâm 1 tầng.
3. **Q3 (`--query 'turbine blade AND Verifier Agent' --cat 10`):** Truy hồi đúng `#064` ([tr. 27](../10_llm_agents_cad_cfd_mdo/B01_2025_MDO_Agent_LLM_Gas_Turbine_Blades_arXiv2511.17511.pdf#page=27), [tr. 43](../10_llm_agents_cad_cfd_mdo/B01_2025_MDO_Agent_LLM_Gas_Turbine_Blades_arXiv2511.17511.pdf#page=43)): phương án cánh tuốc-bin hợp kim niken định hướng GTD-111 do Designer Agent đề xuất và được kiểm định trong quy trình MDO bán tự động (`AI / SURROGATE BENCHMARK + CFD/FEA`).
4. **Q4 (`--query 'diffusion AND centrifugal compressor' --cat 09`):** Truy hồi đúng `#046` ([tr. 2](../09_ai_turbomachinery_performance/D01_2026_Generative_Diffusion_3D_Turbomachinery_Centrifugal_arXiv2607.27093.pdf#page=2), [tr. 3](../09_ai_turbomachinery_performance/D01_2026_Generative_Diffusion_3D_Turbomachinery_Centrifugal_arXiv2607.27093.pdf#page=3)): khung thiết kế ngược 3D bằng Diffusion Model cho máy nén ly tâm, giữ đúng giới hạn mới kiểm chứng CFD số, chưa thử nghiệm quay thực.
5. **Q5 — Đối chứng âm 1 (`--query 'SS316L OR Inconel OR one alloy' --id 073`):** Truy hồi ngay `#073` ([tr. 6](../11_ai_llm_am_process_quality/C01_2026_AgentAM_AI_Agent_Spatter_Defect_LPBF_Optimization_arXiv2611.05171.pdf#page=6), [tr. 7](../11_ai_llm_am_process_quality/C01_2026_AgentAM_AI_Agent_Spatter_Defect_LPBF_Optimization_arXiv2611.05171.pdf#page=7), [tr. 25](../11_ai_llm_am_process_quality/C01_2026_AgentAM_AI_Agent_Spatter_Defect_LPBF_Optimization_arXiv2611.05171.pdf#page=25), [tr. 37](../11_ai_llm_am_process_quality/C01_2026_AgentAM_AI_Agent_Spatter_Defect_LPBF_Optimization_arXiv2611.05171.pdf#page=37)): khẳng định rõ máy chủ MCP của AgentAM **chỉ chấp nhận thép SS316L và trả lỗi từ chối mọi hợp kim khác** để không gán nhầm thông số SS316L sang Inconel 718!
6. **Q6 — Đối chứng âm 2 (`--page 032 1`):** Đối chiếu `SHA-256 MATCH` và xác nhận trực tiếp trang 1 của `#032` là luận văn Giảng dạy tiếng Anh (*The Role of Gender and Language Learning Strategies in Learning English*, Oktay Aslan, METU 2009) — từ chối tuyệt đối việc trích bất kỳ thông số ECU nào từ file này.
7. **Kiểm thử render ảnh PNG (`--render 009 1 --dpi 120`):** Xuất thành công `debug_output/pdf_renders/p009_page1.png` (1200×675 px) phục vụ đọc đồ thị/slide mật độ chữ thấp (`#009`, `#084`) và bản scan NASA 1970s.
8. **Phát hiện & vá lỗi tương thích Windows PowerShell 5.1:** Qua bước kiểm thử trực tiếp, phát hiện PowerShell 5.1 tự bóc dấu ngoặc kép bên trong chuỗi `--query`; đã nâng cấp `tra_cuu.py` dùng `nargs='+'` cho `--query` và chạy lại thành công 5/5 truy vấn.
