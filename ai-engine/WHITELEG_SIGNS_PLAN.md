# Tôm thẻ chân trắng: kiểm kê dữ liệu cho ba dấu hiệu quan sát

## Kết luận sau kiểm tra

**Chưa chạy train model ba dấu hiệu riêng cho tôm thẻ**: các nguồn hiện có chưa
đủ bằng chứng đồng thời về loài, nhãn dấu hiệu và nguồn sử dụng để tạo tập train/
validation/test đúng phạm vi. Không dùng ảnh tôm sú rồi đặt tên model là tôm thẻ.
Không tạo checkpoint mới hoặc thay model đang chạy để thể hiện tiến độ giả.

Đã kiểm kê 3.276 bản ghi ứng viên từ các tập chính, không tính bản augmentation,
crop và box dẫn xuất như ảnh độc lập mới. Đây là kiểm kê metadata, **không phải
đã xem bằng mắt toàn bộ 3.276 ảnh**. Đã xem trực tiếp cả 10 ảnh trong thư mục cào
nhãn đốm trắng: tất cả là nền trắng/bảng màu, không có tôm. Chúng được ghi vào
danh sách loại, giữ nguyên file gốc để truy nguyên.

| Nguồn hiện có | Số ảnh/bản ghi kiểm kê | Quyết định |
|---|---:|---|
| TigerShrimpBD trong curated_v1 | 1.001 | Loại khỏi tập riêng tôm thẻ: nguồn công bố tôm sú |
| ShrimpDiseaseImageBD trong curated_v1 | 1.145 | Chờ xác minh loài từng ảnh; có nhãn nguồn BG/WSSV/kết hợp/Healthy |
| CIFE có nhãn | 860 | Chờ xác minh loài và nhãn; kết quả thử trước còn yếu |
| GitHub đã tải thăm dò | 46 | Chưa xác minh loài, nhãn và quyền train |
| Tập phân loại giống, nhãn the_chan_trang | 214 | Ứng viên tôm thẻ; chưa có nhãn dấu hiệu hoặc đối chứng sức khỏe |
| Ảnh cào đốm trắng | 10 | Đã xem và loại cả 10 vì không phải ảnh tôm |

Số ảnh **đủ bằng chứng cho tập riêng tôm thẻ theo quy tắc kiểm kê này là 0**.
Điều đó không có nghĩa các bộ chưa xác minh hoàn toàn không chứa tôm thẻ; chỉ
có nghĩa chưa đủ cơ sở gán chúng thành tập tôm thẻ đã được kiểm chứng.

## Ba dấu hiệu ưu tiên chuẩn bị

Đây là **ba mục tiêu đề xuất để thu thập/rà nhãn**, chưa phải ba lớp đã có đủ ảnh:

| Mã dấu hiệu | Tên hiển thị | Cần quan sát | Dữ liệu còn thiếu |
|---|---|---|---|
| white_spots_on_carapace | Đốm trắng nhìn thấy trên vỏ | Vỏ/giáp đầu-ngực rõ; phân biệt phản sáng và vật bám | Xác nhận tôm thẻ và rà dấu hiệu trên ảnh BD/WSSV; bổ sung đối chứng dễ nhầm |
| opaque_white_muscle | Cơ/thân trắng đục | Cơ bụng/đuôi rõ qua vỏ; không lấy ảnh nấu chín làm ca bệnh | Chưa có bộ ảnh địa phương được gán nhãn nhóm này; cần nguồn mới |
| dark_gill_region | Vùng mang sẫm/đen | Mặt bên vùng nắp mang rõ | Xác minh loài, nhãn và khung vùng CIFE/BD; thêm nhiều cá thể/ao độc lập |

Không chọn yellow_head_like chỉ vì TigerShrimpBD có sẵn: đó là dữ liệu tôm sú.
Không biến nhãn BG_WSSV thành “dấu hiệu thứ ba”: đó là đồng thời hai dấu hiệu,
không phải một dấu hiệu độc lập. Chưa ưu tiên phân trắng vì ảnh toàn thân thông
thường không bảo đảm thấy được dấu hiệu đó và bộ hiện có không có ảnh gán nhãn.

Tham khảo định nghĩa quan sát, không suy diễn thành chẩn đoán tác nhân:

- [DFO — Black Gill Syndrome](https://www.dfo-mpo.gc.ca/science/aah-saa/diseases-maladies/blgillsp-eng.html): thay đổi màu mang là biểu hiện cần phân biệt với nguyên nhân.
- [NSW — White Spot](https://www.dpird.nsw.gov.au/dpi/biosecurity/aquatic-biosecurity/aquaculture/prawns/white-spot): đốm trắng có thể do nhiều nguyên nhân; ảnh không xác nhận nhiễm WSSV.
- [Cefas — IMNV in Litopenaeus vannamei](https://www.cefas.co.uk/data-and-publications/registry-of-aquatic-pathology/view-record/?id=862): mô tả các ổ trắng ở cơ. Nhãn dự kiến chỉ là độ đục nhìn thấy, không tự gán IMNV/EHP.
- [TigerShrimpBD — nguồn chính](https://data.mendeley.com/datasets/9dj4sk5d55/1): công bố phạm vi tiger shrimp.
- [ShrimpDiseaseImageBD — nguồn chính](https://data.mendeley.com/datasets/jhrtdj9txm/3): các nhãn bệnh nguồn chưa tạo ra nhãn loài từng ảnh trong bản phát hành đang có.

## Cách gán nhãn để train tiếp

Mỗi ảnh có ba nhãn độc lập: true = thấy dấu hiệu được người rà xác nhận;
false = vùng cần quan sát đủ rõ và không thấy dấu hiệu; null = chưa rà/không
quan sát được. Một con có thể có nhiều dấu hiệu. Không biến null thành false.

Nhóm đối chứng là **không thấy ba dấu hiệu mục tiêu sau khi quan sát đủ vùng**,
không phải khẳng định tôm khỏe mạnh hoàn toàn. 214 ảnh phân loại giống không được
tự gán thành đối chứng âm tính. Nhãn nguồn Healthy cũng không tự xác nhận vùng
cơ/mang/vỏ đã được quan sát đủ rõ cho schema mới.

Mỗi ảnh cần nguồn và quyền dùng, bằng chứng loài, người rà dấu hiệu, mã cá thể,
lượt chụp/ao nếu có và vùng nhìn thấy. Nhãn biểu hiện chỉ cần được rà theo hình
ảnh; nếu tuyên bố bệnh/tác nhân thì cần bằng chứng chẩn đoán tương ứng. Không ép
mọi nhãn biểu hiện thành nhãn virus.

Sau khi có dữ liệu đó, gom toàn bộ ảnh cùng cá thể/lượt chụp và ảnh gần trùng
vào cùng split, giữ tập nguồn mới, kiểm tra từng dấu hiệu và khả năng từ chối ảnh
không đủ vùng nhìn. Không dùng số ảnh augmented để thay cho số cá thể độc lập.

## Tệp đã chuẩn bị

Tại `disease_data/whiteleg_signs_audit_v1`:

- `audit.json`: trạng thái chưa đủ dữ liệu, chưa train, chưa tạo checkpoint.
- `candidate_inventory.json`: các bản ghi ứng viên và lý do chưa được dùng.
- `legacy_exclusions.json`: hash của 10 ảnh cào sai, loại khỏi tập dự kiến.
- `legacy_crawl_review.jpg`: bảng ảnh chứng minh lỗi dữ liệu cào.
- `annotation_template.json`: mẫu nhãn ba dấu hiệu độc lập, có giá trị unknown.

Script: `scripts/audit_whiteleg_signs.py`; đầu ra được bảo vệ khỏi ghi đè.
API/UI bệnh chưa được bật. Việc còn thiếu là dữ liệu đúng loài và nhãn quan sát,
không phải chạy lại lệnh train trên tập bệnh cũ.
