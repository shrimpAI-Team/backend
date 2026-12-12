# Tách và đếm cá thể cho 8 nhóm

Đây là nhánh thử nghiệm; việc có ảnh train cho đủ 8 nhóm không đồng nghĩa đã đạt chất lượng sử dụng thực tế.

## Ảnh và nhãn

- 80 ảnh gốc được giữ nguyên tại `segmentation/annotation_batch_eight_groups/images`.
- Nhãn sau rà soát: `segmentation/annotation_batch_eight_reviewed_v3` — 34 ảnh, 49 cá thể. `images` chứa ảnh, `labels` chứa polygon YOLO lớp 0, `review` chứa ảnh chồng mask.
- Cả 8 nhóm: tép kiểng, tôm thẻ chân trắng, tôm càng xanh, tôm đất, tôm hùm, tôm hùm đất, tôm sú, tôm tít.
- Vẽ thân nhìn thấy được, gồm giáp đầu ngực/bụng/quạt đuôi; không tính râu, chân, càng vào biên thân. Cá thể bị cắt mép ảnh vẫn được gán nhãn khi phân biệt được rõ.
- Các ảnh cát có tôm hùm bị cắt mép đã gán nhãn cả cá thể phụ; ảnh cùng loạt chụp được giữ cùng nhóm.
- Bỏ ảnh bị tay che phần lớn thân, quá nhỏ, phản sáng mạnh hoặc thành đống không tách được đủ từng cá thể. 46 ảnh còn lại ở lô gốc vẫn chờ xử lý; không được coi là negative.
- Nguồn nhãn là `assistant_manual_visible_body_polygon`, reviewer là `assistant_visual_review`; không phải xác nhận của chuyên gia. Quyền sử dụng ảnh mạng của bộ phân loại gốc chưa được xác minh riêng; không mặc định được phân phối công khai.

Lệnh tái tạo nhãn sau khi đã xem ảnh: `python scripts/annotate_eight_groups.py`. Script giữ nguyên lô gốc và từ chối ghi đè output đã tồn tại.

## Dataset và huấn luyện

`segmentation/datasets/eight_groups_masks_v1`: 17 train, 8 validation, 9 test. Mỗi nhóm có ảnh ở cả ba split; đây là số lượng rất nhỏ.

`segmentation/datasets/eight_groups_v5`: kết hợp nhãn mới với pilot và một phần train CSIRO; 415 ảnh, 1.611 cá thể. Train 144 ảnh/357 cá thể, validation 137/694, test 134/560. Negative lần lượt 40/10/10. Các split cũ được giữ nguyên và kiểm tra trùng ảnh giữa toàn bộ nguồn.

V4 là đợt warm-start; v5 sửa ảnh `tom_su_image_01096` từ 5 thành 7 cá thể sau khi xem ảnh gốc đầy đủ. `scripts/correct_eight_dataset.py` tạo phiên bản mới, không sửa nhãn khi một tiến trình train đang chạy. Ảnh và split không đổi; chỉ nhãn TRAIN của ảnh này thay đổi. Không dùng v4 làm bản phát hành.

```powershell
.\venv\Scripts\python.exe scripts/segmentation_model.py train --data segmentation/datasets/eight_groups_v5 --base models/segmentation_eight_v4/shrimp_segment_best.pt --output models/segmentation_eight_v5 --epochs 10 --batch 4 --imgsz 512 --device cpu --learning-rate 0.0002 --freeze 10 --allow-assistant-labels
```

Output phải mới cho mỗi lần chạy. Checkpoint này không ghi đè model phân loại giống và không tự kích hoạt số đếm trên ứng dụng.

## Chọn ngưỡng và đánh giá

Chỉ chọn model/ngưỡng trên validation. Tùy chọn `--species-balanced` cân bằng sai số giữa 8 nhóm; negative phải có trong validation. Hồ sơ lưu hash checkpoint, hash manifest và kích thước ảnh để tránh dùng nhầm cấu hình.

```powershell
.\venv\Scripts\python.exe scripts/finalize_eight_groups.py --data segmentation/datasets/eight_groups_v5 --model models/segmentation_eight_v5
```

Lệnh này so sánh checkpoint best/last bằng validation, lưu `eight_group_candidate.pt`, `threshold_calibration.json`, rồi tạo `eight_group_test/report.json` và `EIGHT_GROUP_RESULTS.md`. Chỉ mở test sau khi chốt cấu hình; script từ chối ghi đè các output cũ.

Báo cáo riêng từng nhóm: sai số đếm, đếm đúng hoàn toàn, mask precision/recall ở IoU 0,5 với ghép cá thể một-một. Có ảnh đối chiếu nhãn và dự đoán. Đếm đúng số lượng nhưng mask sai vị trí không được coi là mask đúng. Đa số nhóm chỉ có một ảnh test mới; báo cáo này là chẩn đoán pilot, chưa đủ bằng chứng bật tính năng chính thức.

Test cũ của v3 đã được xem trong đợt trước; không coi việc chạy lại test cũ là một lần đánh giá độc lập mới. Báo cáo `eight_group_test` chỉ dùng phần holdout mới của lô 8 nhóm. Sau khi mở test mới, không điều chỉnh ngưỡng theo nó.

## Điều kiện để tiến tới sử dụng thực tế

Cần thêm ảnh nhiều con có mask cho từng nhóm, bối cảnh gần với ảnh người dùng, nhãn được người có chuyên môn kiểm tra và tập test độc lập đủ lớn. Đặc biệt, số ảnh nhiều con hiện tập trung ở tôm sú/tôm thẻ; chưa thể xác nhận đếm nhiều con ở cả 8 nhóm.

Tách và đếm chỉ phục vụ số cá thể và mask theo pixel. Đo cm cần vật chuẩn, khối lượng cần mẫu cân; chưa suy ra màu chuẩn, độ đồng đều kích cỡ hay dấu hiệu bệnh từ checkpoint này.
