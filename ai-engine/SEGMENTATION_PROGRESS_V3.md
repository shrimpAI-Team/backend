# Tiến độ tách và đếm cá thể — 2026-11-08

## Trạng thái

Đã chuẩn bị dữ liệu nhiều con thật, huấn luyện và đánh giá checkpoint thử nghiệm.
Chưa đủ chất lượng để bật đếm tự động trong ứng dụng; chưa hoàn thành phần 4 cho cả 8 nhóm.
Checkpoint phân loại giống đang phục vụ không được thay bằng model segmentation này.

## Dữ liệu và nguồn

- Nguồn công khai: CSIRO, *Aquaculture dataset: Black tiger prawn segmentation*, DOI 10.25919/02ve-8m73, https://data.csiro.au/collection/csiro:56434 , CC BY 4.0.
- Tác giả: Mingze Xi, Ashfaqur Rahman, Chuong Nguyen, Stuart Arnold, John McCulloch (2022).
- Archive SHA256: `35d6a3c4dbadf53bdc25fe00cdb6cd8b0a05df183066369d07e8619a2ad8c393`.
- Dùng các ảnh có nhãn rõ ràng trong first-fold train/test; không biến ảnh chưa gán nhãn thành negative.
- Sau kiểm tra: 678 ảnh, 3.940 polygon; loại toàn bộ 23 ảnh có annotation không hỗ trợ/không hợp lệ.
- Chuyển về một lớp `shrimp_body`, đơn giản hóa contour 0,5 pixel; chia lại theo nhóm ngày/ao và ảnh gần trùng. Đây là split mới, không phải benchmark chính thức của tác giả.
- Dataset `segmentation/datasets/multi_prawn_v3`: 541 ảnh, 2.549 cá thể. Train 287 ảnh/1.319 cá thể; validation 129/684; test 125/546.
- Để chạy CPU, chỉ lấy 200 ảnh TRAIN CSIRO, giữ toàn bộ validation/test. Kết hợp pilot, negative đã sàng lọc và collage train-only. Nhãn assistant vẫn là nhãn nháp, không phải xác nhận chuyên gia.
- Bộ bổ sung chủ yếu tôm sú. 80 ảnh mới cho cả 8 nhóm ở `segmentation/annotation_batch_eight_groups`; 13 mask nháp cho 5 nhóm thiếu dữ liệu ở `draft_review`, chưa được đưa vào train.

## Huấn luyện và kiểm tra

`models/segmentation_multi_v3/shrimp_segment_best.pt`

SHA256: `dee324d6d9c1e140eefc9a52caff131a9573460b34dab2a26bdcdae443ef9130`.

Fine-tune 12 epochs, CPU, ảnh 512, batch 4, AdamW lr 0,0003, freeze 10, nbs=batch.
Đã sửa profile huấn luyện dữ liệu nhỏ để tránh tích lũy gradient quá nhiều bước và augmentation quá mạnh.
10 kiểm tra segmentation và kiểm tra importer CSIRO đạt.

Ngưỡng 0,4 được chọn trên validation trước khi mở test; không chọn bằng test.

| Chỉ số | Test |
|---|---:|
| Ảnh có tôm | 115 |
| Sai số đếm tuyệt đối trung bình trên ảnh có tôm | 1,38 con/ảnh |
| Đếm đúng hoàn toàn trên ảnh có tôm | 27,8% (32/115) |
| Ảnh có tôm nhưng dự đoán 0 | 6 |
| Ảnh negative có phát hiện nhầm | 0/10 |
| Mask mAP50 | 57,5% |
| Mask mAP50–95 | 18,2% |

10 negative là mẫu nhỏ; không suy ra khả năng chống nhận nhầm tổng quát.
Kiểm tra định tính 4 ảnh nhiều con khác bối cảnh vẫn đếm thiếu (0/3/1/0 so với tham chiếu assistant 4/6/3/6); không dùng nhóm ảnh này để chọn ngưỡng.
Đã xem ảnh overlay test: có phát hiện cá thể nhưng còn bỏ sót, mask chưa chính xác. Test hiện đã được sử dụng; lần phát triển tiếp cần thêm tập test độc lập để đánh giá cuối cùng.

## Việc còn lại

1. Rà soát và hoàn thiện mask cho 80 ảnh của 8 nhóm, ưu tiên ảnh nhiều con, chạm nhau và bối cảnh ứng dụng. 13 nhãn nháp phải được kiểm tra trước khi nhập dataset.
2. Bổ sung các nhóm ngoài tôm sú từ nguồn có quyền sử dụng, ghi nguồn và nhóm lượt chụp; tăng dữ liệu nhiều con thực thay vì dựa vào collage.
3. Huấn luyện trên đầy đủ ảnh train bằng GPU, đánh giá riêng từng nhóm và điều kiện chụp; không tiếp tục tối ưu trên test đã mở.
4. Chỉ tích hợp số đếm khi sai số đáp ứng yêu cầu sử dụng và đã kiểm tra mask. Kích thước cm cần vật chuẩn, khối lượng cần dữ liệu cân, màu sắc cần quy trình ánh sáng, bệnh lý cần nhãn riêng.

Chi tiết máy đọc được: `models/segmentation_multi_v3/threshold_calibration.json`, `test_evaluation/report.json`, `real_multi_audit/report.json` và attribution trong dataset.
