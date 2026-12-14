# Hướng dẫn Chạy Bộ giải 3D `JE-180` trên Cloud / Google Colab (Phương án 2A)

> **Lý do chọn Phương án 2A:** Máy Windows cục bộ (`Pentium G4400`, `3,94 GB RAM`, `VT-x = False`, ổ `C:` còn `7,7 GB`) không đủ tài nguyên cho WSL2 và 3D CFD/FEA. Gói `2A` đẩy phần tính toán 3D nặng lên **Google Colab miễn phí** (cho CAD STEP, ROSS, CalculiX 3D) và **Cloud Ubuntu VM** (cho 3D CFD `SU2` / `OpenFOAM`), rồi kéo kết quả nhẹ (< 5 MB) về máy này để chấm cổng tất định.

---

## Chặng 1 — Miễn phí trên Google Colab (Chốt `G3.1 STEP`, `G4.5 ROSS` & `G4.4 CalculiX 3D`)

**Thời gian:** ~5–8 phút · **Chi phí:** 0 đồng · **Không cần thẻ tín dụng**

1. Trên máy Windows này, gói bundle đã được đóng sẵn tại:
   - `cloud/je180_cloud_bundle.zip` *(tạo lại bất cứ lúc nào bằng `python -X utf8 cloud/package_cloud_bundle.py`)*.
2. Mở trình duyệt vào **https://colab.research.google.com/** → chọn **File → Upload notebook** → chọn file:
   - `cloud/JE180_Colab_3D_CAD_ROSS_CalculiX.ipynb`
3. Chạy lần lượt từ **Cell 1 → Cell 6** (ở Cell 1 chọn upload `cloud/je180_cloud_bundle.zip`):
   - **Cell 3:** `CadQuery` xuất 6 file `STEP` chuẩn OpenCascade + kiểm tra `BRepCheck` → `cad/step/step_brep_check.json`.
   - **Cell 4:** `ROSS` chạy Timoshenko + con quay + quét độ cứng `0,5×–2,0×` + ISO 1940 G2.5 → `fea/rotor_campbell_ross.json`.
   - **Cell 5:** `Gmsh` tự động chia lưới 3D bậc 2 (`C3D10`) + `CalculiX (ccx)` giải đối xứng tuần hoàn cho cả **blisk tuốc-bin cổ đặc IN713C (1/31)** và **bánh nén Ti-6Al-4V (1/10)** → `fea/structural_signoff.json` + `fea/campbell_3d_calculix.csv`.
   - **Cell 6:** Trình duyệt tự tải xuống file **`je180_cloud_results.zip`**.
4. Trên máy Windows này, chạy đúng 1 lệnh để nạp kết quả 3D về thư mục dự án và chấm lại toàn bộ cổng tất định:
   ```powershell
   python -X utf8 cloud/import_cloud_results.py C:\Users\Kamira\Downloads\je180_cloud_results.zip
   ```
   *(Cổng `G3_1_step_brep_check` và `G4_5_ross_timoshenko` sẽ tự động chuyển sang **`PASS`** nếu đạt chuẩn; riêng `G4_4` sẽ ký duyệt xong Burst/Goodman/Campbell/Zero-Rub 3D và giữ lại đúng 1 cờ trung thực `creep_lmp_ge_15h = False` cho đến khi nạp đủ PDF đường cong rão P0 vào `papers/00_inbox/`!)*

---

## Chặng 2 — Cloud Ubuntu VM cho 3D CFD/CHT nặng (`G4.1 SU2`, `G4.2 OpenFOAM`, `G4.3 CHT`, `G5.1 Nozzle/S-Duct`)

**Cấu hình VM khuyến nghị:** Ubuntu 22.04 hoặc 24.04 LTS · **16 vCPU / 32–64 GB RAM / 50 GB SSD** (GCP `c3-standard-16`, AWS `c7i.4xlarge`, Hetzner `CCX43`, hoặc Vast.ai/RunPod CPU instance — chi phí ~\$0,15–\$0,50/giờ).

1. Upload `cloud/je180_cloud_bundle.zip` lên VM bằng `scp`:
   ```bash
   scp cloud/je180_cloud_bundle.zip ubuntu@<VM_IP>:~/
   ```
2. SSH vào VM và chạy 1 lệnh cài toàn bộ `Gmsh + OpenFOAM + SU2 v8 MPI + CalculiX + Python venv`:
   ```bash
   unzip ~/je180_cloud_bundle.zip -d ~/jet_engine
   cd ~/jet_engine
   bash cloud/setup_ubuntu_cloud_vm.sh
   ```
3. Mở shell mới (`source ~/.bashrc && source ~/.venvs/je180-3d/bin/activate`) để chạy song song 16 lõi MPI cho từng bước CFD:
   - **Step 4.1 (Máy nén + Diffuser `SU2` RANS + URANS biên surge `#007` tr. 63):**
     ```bash
     mpirun -n 16 SU2_CFD cfd/su2/compressor_rans.cfg
     ```
   - **Step 4.2 (Buồng đốt `OpenFOAM` lạnh `rhoSimpleFoam` → nóng `reactingFoam` + P1):**
     ```bash
     cd cfd/openfoam/combustor_reacting && decomposePar && mpirun -np 16 reactingFoam -parallel
     ```
   - **Step 4.3 (Tuốc-bin `SU2` + CHT `chtMultiRegionFoam`):**
     ```bash
     mpirun -n 16 SU2_CFD cfd/su2/turbine_rans.cfg
     ```
   - **Step 5.1 (Benchmark Wellborn S-duct `#035/#036` + Vòi phụt hội tụ `OpenFOAM`):**
     ```bash
     cd cfd/openfoam/nozzle_and_sduct && mpirun -np 16 rhoSimpleFoam -parallel
     ```
4. Đóng gói kết quả cuối (`compressor_map.csv`, `combustor_report.json`, `turbine_cht_report.json`, `inlet_nozzle_report.json`, `*.step`, `*.json`) về máy Windows:
   ```bash
   cd ~/jet_engine && python cloud/package_cloud_bundle.py --pack-results
   ```
   rồi chạy `python -X utf8 cloud/import_cloud_results.py je180_cloud_results.zip` trên máy Windows để tự động xác nhận toàn bộ cổng `G4.1–G4.5` & `G5.1`!
