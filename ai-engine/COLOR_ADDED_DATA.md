# Bổ sung ảnh và mask cho 8 nhóm

Đã chọn thêm 8 ảnh từ kho `datasets_curated_v1` hiện có (không phải ảnh mới tải
từ Internet), mỗi nhóm một ảnh. Ảnh gốc và polygon được lưu riêng tại
`segmentation/annotation_batch_color_added_v1/images` và `labels`; ảnh đối chiếu
biên mask nằm trong `review`. Nguồn đường dẫn/hash/capture group được giữ trong
`annotation_manifest.csv`. Các ảnh khác của lô sàng lọc vẫn chưa có nhãn và không
được mặc định thành negative.

Tám nhóm: tép kiểng, tôm thẻ chân trắng, tôm càng xanh, tôm đất, tôm hùm, tôm hùm
đất, tôm sú, tôm tít. Polygon chỉ phần thân nhìn thấy, loại chân/râu/càng. Đã xem
ảnh chồng mask và sửa biên tôm hùm sau khi xem ảnh gốc. Đây là nhãn assistant xấp
xỉ, chưa có xác nhận chuyên gia; nguồn ảnh mạng chưa được xác minh quyền phân
phối riêng. Giữ dữ liệu ngoài Git theo cấu hình ignore hiện có.

`segmentation/datasets/color_masks_added_v1` giữ nguyên holdout của `color_masks_v2`,
chỉ bổ sung 8 ảnh vào train. Đã kiểm tra hash và ảnh gần trùng giữa các split.
Dataset có 153 file: 116 train, 18 validation, 19 test. Các bản lặp train của đợt
trước vẫn chỉ là lấy mẫu lặp, không phải ảnh độc lập mới.

Fine-tune từ `models/shell_color_v2_training/shrimp_segment_best.pt`, 8 epoch,
batch 4, ảnh 512, AdamW lr 0,0001, freeze 10, CPU. Log tại
`models/color_added_training.log`; checkpoint/báo cáo tại `models/shell_color_added_v1`.

Chọn cấu hình bằng validation và so vùng lõi lấy màu với polygon tham chiếu.
Chỉ thay checkpoint phục vụ nếu ứng viên vượt kiểm tra; không mở test để điều
chỉnh ngưỡng. Tăng 1 ảnh mỗi nhóm là bổ sung nhỏ, chưa đủ bằng chứng cho khả năng
nhận diện ổn định ngoài thực tế; không đồng nhất “đã train đủ nhóm” với “đạt đủ nhóm”.

## Kết quả

Đã train xong 8 epoch. Ngưỡng chọn trên validation: 0,8, ảnh 512. Validation 2/8 ảnh dương được chấp nhận, cả hai có vùng lõi đạt >=90% pixel trong thân. Test cố định 2/9 ảnh dương được chấp nhận và đạt tiêu chí, 0/10 negative trả màu. Hai nhóm được chấp nhận là tôm đất và tôm hùm đất. Những con số nhỏ này không chứng minh độ chính xác thực tế cho cả 8 nhóm. Test đã được mở; không dùng lại để tối ưu ngưỡng.

Đã tạo artifact phục vụ thử nghiệm `models/shell_color_v2/body_mask.pt` và `profile.json`, giữ nguyên v1 để đối chiếu/khôi phục. Mặc định shell_color.py dùng v2; biến SHRIMP_COLOR_MODEL_PATH nếu đặt sẽ ghi đè mặc định. Cần khởi động lại Python/backend để dùng mã mới. Độ trong suốt và bệnh lý vẫn chưa đánh giá.
