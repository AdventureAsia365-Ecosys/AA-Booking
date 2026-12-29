"""The operator's guide of the traveller bands of the computed price matrix (AA-1175, bk-066; AA-1356 relabel:
"Per-person price for N travellers (private tour)"; :mod:`app.pricing.pax_bands`) and of the price version spans and
end reminders (AA-1446, :mod:`app.pricing.policy_params_price_versions`) and the bulk confirm cap of the suggested tour
DMCs (AA-1438), in the shape of :mod:`app.pricing.policy_guides` (split out of it: file size limit). Text only."""

from __future__ import annotations

PARTS = ("what", "raise", "lower", "when", "example")


def _g(en: tuple[str, str, str, str, str], vi: tuple[str, str, str, str, str]) -> dict[str, dict[str, str]]:
    return {"en": dict(zip(PARTS, en, strict=True)), "vi": dict(zip(PARTS, vi, strict=True))}


PRICES_GUIDES: dict[str, dict[str, dict[str, str]]] = {
    "price_pax_bands": _g(
        (
            "The numbers of travellers the computed price matrix of a tour is priced for. Every AA tour is a private "
            "tour (FIT): one agency's own party travels alone, so the price per person depends on how many travellers "
            "share the car, the guide and the rooms. Each band gets its own price per person, worked out for the "
            "band's fewest travellers: fixed costs are shared by the fewest people there, so that price covers the "
            "whole band. The agency tariff lists one price per band. An agency quote does not read the bands: it "
            "prices the real number of travellers from the tour's costs, so it can be lower than the tariff row of "
            "that band. Hand prices of a price version or the workbook may use any numbers of travellers and win "
            "over a computed row they cover.",
            "More or narrower bands: each number of travellers gets a price closer to its real cost (4 travellers on "
            "their own pay less per person than in a 3-4 band priced for 3). The matrix holds more rows per date "
            "window, so fewer future date windows fit in its 200 rows (the latest are left out first).",
            "Fewer or wider bands: a shorter matrix with more future date windows; a party at the top of a wide band "
            "pays the price of the band's fewest travellers, which is higher per person.",
            "Change it when the business changes the numbers of travellers it prices. Computed prices change only at "
            "the next recompute (the automatic one after the approval or on the effective day, Recompute prices on "
            "Price setup, or Recompute from rates on a trip plan); until then the matrix keeps the rows of the old "
            "bands. A band is a price step, never a condition: a party of any size is quoted.",
            "Starting value 1, 2, 3, 4, 5-7, 8-10, 11+ travellers: the business owner's 2, 4, 5-7 and 8-10 bands, "
            "with 3 on its own and an open top band from 11.",
        ),
        (
            "Các số khách mà ma trận giá tính tự động của một tour được tính cho. Mọi tour AA là tour riêng (FIT): "
            "khách của một đại lý đi riêng, nên giá mỗi khách tuỳ số khách cùng chia xe, hướng dẫn viên và phòng. Mỗi "
            "bậc có giá riêng cho mỗi khách, tính cho số khách ít nhất của bậc: chi phí cố định được chia cho ít "
            "người nhất ở đó, nên giá ấy đủ cho cả bậc. Biểu giá đại lý ghi một giá cho mỗi bậc. Báo giá cho đại lý "
            "không đọc các bậc: nó tính giá cho đúng số khách từ chi phí của tour, nên có thể thấp hơn dòng biểu giá "
            "của bậc đó. Giá nhập tay trong phiên bản giá hoặc file Excel được dùng số khách bất kỳ và thắng dòng "
            "tính tự động mà nó phủ.",
            "Nhiều bậc hơn hoặc bậc hẹp hơn: mỗi số khách có giá sát chi phí thật hơn (4 khách đứng riêng trả mỗi "
            "người ít hơn so với bậc 3-4 tính cho 3 khách). Ma trận có nhiều dòng hơn cho mỗi khoảng ngày, nên ít "
            "khoảng ngày tương lai vừa 200 dòng của nó hơn (khoảng xa nhất bị bỏ trước).",
            "Ít bậc hơn hoặc bậc rộng hơn: ma trận ngắn hơn, nhiều khoảng ngày tương lai hơn; nhóm khách ở đầu trên "
            "của một bậc rộng trả giá của số khách ít nhất bậc đó, tính mỗi người cao hơn.",
            "Đổi khi doanh nghiệp đổi các số khách mình tính giá. Giá tính tự động chỉ đổi ở lần tính lại kế tiếp (lần "
            "tự động sau khi duyệt hoặc vào ngày hiệu lực, Tính lại giá ở Thiết lập giá, hoặc Tính lại từ giá trên "
            "một kế hoạch chuyến đi); tới lúc đó ma trận giữ các dòng của bậc cũ. Bậc chỉ là nấc giá, không phải "
            "điều kiện: số khách nào cũng được báo giá.",
            "Giá trị ban đầu 1, 2, 3, 4, 5-7, 8-10, 11+ khách: các bậc 2, 4, 5-7 và 8-10 của chủ doanh nghiệp, thêm "
            "bậc 3 riêng và bậc trên cùng để mở từ 11.",
        ),
    ),
    "price_version_max_years": _g(
        (
            "How many years of travel dates one price version of a tour may cover. Suppliers often give prices for "
            "two years at once, as cycles that repeat by month or season; one version then holds them all, each date "
            "range inside it kept to the longest date range. A version whose travel dates run longer is refused "
            "when it is saved or submitted.",
            "Longer: one version can hold more years of prices, and fewer versions need making and approving; a "
            "price that was typed long ago stays in force longer before anyone looks at it again.",
            "Shorter: versions cover fewer years, so prices are made and approved again more often; a supplier "
            "price list for two years must then be split over several versions.",
            "Change it when the suppliers' price lists change length. It applies to versions saved or submitted "
            "after the change; published versions keep their dates. It cannot be shorter than the longest date range.",
            "Starting value 2 years: the business owner asked that one tour price version covers up to two years.",
        ),
        (
            "Một phiên bản giá của tour được phủ tối đa bao nhiêu năm ngày đi. Nhà cung cấp thường đưa giá cho hai "
            "năm một lần, theo chu kỳ lặp lại theo tháng hoặc mùa; khi đó một phiên bản chứa hết, mỗi khoảng ngày "
            "bên trong không dài quá khoảng ngày dài nhất. Phiên bản có ngày đi dài hơn bị từ chối khi lưu hoặc gửi "
            "duyệt.",
            "Dài hơn: một phiên bản chứa được nhiều năm giá hơn, ít phiên bản phải tạo và duyệt hơn; một giá nhập từ "
            "lâu còn hiệu lực lâu hơn trước khi có người xem lại.",
            "Ngắn hơn: phiên bản phủ ít năm hơn, nên giá được làm và duyệt lại thường hơn; bảng giá hai năm của nhà "
            "cung cấp phải chia ra nhiều phiên bản.",
            "Đổi khi độ dài bảng giá của nhà cung cấp thay đổi. Áp dụng cho phiên bản lưu hoặc gửi duyệt sau khi đổi; "
            "phiên bản đã xuất bản giữ nguyên ngày. Không được ngắn hơn khoảng ngày dài nhất.",
            "Giá trị ban đầu 2 năm: chủ doanh nghiệp yêu cầu một phiên bản giá tour phủ được tới hai năm.",
        ),
    ),
    "price_range_max_years": _g(
        (
            "How many years one date range typed in may cover: a price row of a price version, or a season range "
            "of a season calendar. Prices that repeat each year are entered as one range per year (Repeat for next "
            "year copies them), so a price never runs on unchecked into the next year by mistake.",
            "Longer: one row or season range may cover more than a year, fewer rows to type; a yearly price change "
            "is then easy to miss, because one row already covers the next year.",
            "Shorter: every range is cut at the year, so each year's prices are typed and checked on their own.",
            "Change it only if the suppliers price longer periods with one price. It applies to rows and season "
            "ranges saved after the change; it cannot be longer than the longest price version.",
            "Starting value 1 year: the business owner's rule that each date range typed in stays at most one year.",
        ),
        (
            "Một khoảng ngày nhập tay được dài tối đa bao nhiêu năm: một dòng giá của phiên bản giá, hoặc một khoảng "
            "mùa của lịch mùa. Giá lặp lại mỗi năm được nhập một khoảng cho mỗi năm (Lặp cho năm sau sao chép "
            "chúng), nên một giá không vô tình kéo sang năm sau mà không ai kiểm.",
            "Dài hơn: một dòng hoặc một khoảng mùa phủ được hơn một năm, ít dòng phải nhập hơn; việc đổi giá hằng năm "
            "dễ bị sót, vì một dòng đã phủ cả năm sau.",
            "Ngắn hơn: mọi khoảng bị cắt theo năm, nên giá mỗi năm được nhập và kiểm riêng.",
            "Chỉ đổi khi nhà cung cấp tính một giá cho khoảng dài hơn. Áp dụng cho dòng và khoảng mùa lưu sau khi "
            "đổi; không được dài hơn phiên bản giá dài nhất.",
            "Giá trị ban đầu 1 năm: quy tắc của chủ doanh nghiệp là mỗi khoảng ngày nhập tay tối đa một năm.",
        ),
    ),
    "price_version_reminder_days": _g(
        (
            "The days before a published price version ends that the pricing staff are reminded, when no later "
            "published version of the tour starts right after it. Each step shows the version on Today (Price "
            "versions ending) and sends one e-mail to the staff roles of the price version end e-mail setting, once "
            "per step. After the end date the agency product feed marks the tour as waiting for new prices; a quote "
            "already sent keeps its price until the quote expires.",
            "More steps or earlier steps: the staff hear about a version running out more often or sooner, more "
            "time to agree new prices with the supplier, more reminders in the inbox.",
            "Fewer steps or later steps: fewer reminders; a version may run out before the new prices are made "
            "and approved.",
            "Change it when new prices regularly arrive too late, or when the reminders come so early nobody acts "
            "on them. A new step applies from the next daily run; a step already sent is never sent again.",
            "Starting value 7, 30 and 60 days: two months, one month and one week before the end, as the business "
            "owner asked.",
        ),
        (
            "Số ngày trước khi một phiên bản giá đã xuất bản hết hạn mà nhân viên giá được nhắc, khi không có phiên "
            "bản xuất bản nào sau đó của tour bắt đầu ngay tiếp theo. Mỗi mốc hiện phiên bản ở Hôm nay (Phiên bản "
            "giá sắp hết hạn) và gửi một e-mail cho các vai trò nhân viên của thiết lập e-mail hết hạn phiên bản giá, "
            "mỗi mốc một lần. Sau ngày kết thúc, danh sách sản phẩm gửi đại lý đánh dấu tour đang chờ giá mới; báo "
            "giá đã gửi giữ giá của nó tới khi báo giá hết hạn.",
            "Nhiều mốc hơn hoặc mốc sớm hơn: nhân viên được báo thường hơn hoặc sớm hơn, có thêm thời gian thoả "
            "thuận giá mới với nhà cung cấp, hộp thư có nhiều nhắc nhở hơn.",
            "Ít mốc hơn hoặc mốc muộn hơn: ít nhắc nhở hơn; một phiên bản có thể hết hạn trước khi giá mới được làm "
            "và duyệt.",
            "Đổi khi giá mới thường đến quá muộn, hoặc khi nhắc nhở đến sớm tới mức không ai làm. Mốc mới áp dụng từ "
            "lần chạy hằng ngày kế tiếp; mốc đã gửi không bao giờ gửi lại.",
            "Giá trị ban đầu 7, 30 và 60 ngày: hai tháng, một tháng và một tuần trước khi hết hạn, theo yêu cầu của "
            "chủ doanh nghiệp.",
        ),
    ),
    "price_version_reminder_mail_roles": _g(
        (
            "Which Booking staff roles get the e-mail at each reminder step before a published price version ends: "
            "every active member of these roles with an e-mail address gets one e-mail per version and step. A "
            "custom role counts as the built-in role it was cloned from while it is not archived and can still make "
            "price versions. Today's list on Price setup and the Today row are not changed by it.",
            "Adding a role: more people are told, also those who only read prices and cannot make the next version.",
            "Removing a role: fewer people are told; an empty list sends no e-mail (the Today row and the list on "
            "Price setup stay).",
            "Add the B2B desk or Finance when they quote or plan with the tour prices; remove Admin when the tech lead "
            "does not make price versions and the e-mail is noise.",
            "Starting value: Admin and Product & operations, the roles that make price versions.",
        ),
        (
            "Những vai trò nhân viên Booking nào nhận e-mail ở mỗi mốc nhắc trước khi một phiên bản giá đã xuất bản "
            "hết hạn: mọi thành viên đang hoạt động của các vai trò này có địa chỉ e-mail nhận một e-mail cho mỗi "
            "phiên bản và mốc. Một vai trò tuỳ chỉnh được tính như vai trò dựng sẵn mà nó được sao chép từ đó, khi "
            "chưa lưu trữ và còn quyền làm phiên bản giá. Danh sách ở Thiết lập giá và dòng ở Hôm nay không đổi theo "
            "thiết lập này.",
            "Thêm một vai trò: nhiều người được báo hơn, kể cả người chỉ xem giá và không làm được phiên bản sau.",
            "Bỏ một vai trò: ít người được báo hơn; danh sách trống thì không gửi e-mail (dòng ở Hôm nay và danh "
            "sách ở Thiết lập giá vẫn còn).",
            "Thêm Bàn B2B hoặc Tài chính khi họ báo giá hoặc lên kế hoạch theo giá tour; bỏ Quản trị khi tech lead "
            "không làm phiên bản giá và e-mail làm phiền.",
            "Giá trị ban đầu: Quản trị và Sản phẩm & điều hành, các vai trò làm phiên bản giá.",
        ),
    ),
    "rehearsal_set_max": _g(
        (
            "How many tours the pilot rehearsal set may hold. An administrator puts tours in the set on the "
            "development system; the test pricing account may then give them simulated prices, each shown as "
            "'simulated - rehearsal'. No other tour gets one.",
            "Higher: a rehearsal over more of the catalogue; more simulated prices to remove before the pilot.",
            "Lower: a smaller exception; a set already larger stays until it is next changed.",
            "Change it only while the pilot is being rehearsed. Before the first real agency data the simulated prices "
            "are removed and the set is emptied, whatever the number.",
            "Starting value 50 tours: the business owner chooses 30 to 50 pilot tours.",
        ),
        (
            "Bộ tour diễn tập pilot được chứa tối đa bao nhiêu tour. Quản trị viên đưa tour vào bộ này trên hệ thống "
            "phát triển; tài khoản giá thử nghiệm khi đó được đặt giá mô phỏng cho chúng, mỗi giá đều hiện nhãn "
            "'simulated - rehearsal'. Không tour nào khác có giá mô phỏng.",
            "Cao hơn: diễn tập trên nhiều tour hơn; phải gỡ nhiều giá mô phỏng hơn trước khi chạy pilot.",
            "Thấp hơn: ngoại lệ nhỏ hơn; bộ đang lớn hơn vẫn giữ nguyên tới lần sửa kế tiếp.",
            "Chỉ đổi trong lúc diễn tập pilot. Trước khi có dữ liệu đại lý thật, giá mô phỏng được gỡ và bộ tour được "
            "làm rỗng, bất kể con số này.",
            "Giá trị ban đầu 50 tour: chủ doanh nghiệp chọn 30 đến 50 tour pilot.",
        ),
    ),
    "tour_dmc_confirm_max": _g(
        (
            "How many trip plans one bulk confirm of the suggested DMCs may change. Booking suggests the operating "
            "DMC of every tour that has none from the supplier CIS links to it (an old DMC merged into another is "
            "replaced by the new one; a hidden, inactive or non-DMC supplier is never suggested). Confirming a list "
            "of more tours is refused; confirming every pending tour stops at this number and says how many are left.",
            "Higher: fewer clicks to fill many tours at once; one mistaken confirm touches more tours before anyone "
            "notices (each confirm can still be undone as a whole from its audit rows).",
            "Lower: a mistaken confirm stays small; filling a large catalogue takes more confirms.",
            "Change it when the catalogue grows or staff want smaller steps. It applies to the next confirm; a DMC "
            "staff already set on a tour is never overwritten whatever the number.",
            "Starting value 500 tours: the first fill of the catalogue takes two confirms.",
        ),
        (
            "Một lần xác nhận hàng loạt DMC được gợi ý được đổi tối đa bao nhiêu kế hoạch chuyến đi. Booking gợi ý DMC "
            "vận hành cho mọi tour chưa có, từ nhà cung cấp mà CIS liên kết với tour (DMC cũ đã gộp vào DMC khác thì "
            "thay bằng DMC mới; nhà cung cấp bị ẩn, ngừng hoạt động hoặc không phải DMC thì không bao giờ được gợi ý). "
            "Xác nhận một danh sách nhiều tour hơn bị từ chối; xác nhận mọi tour đang chờ dừng ở con số này và báo "
            "còn lại bao nhiêu.",
            "Cao hơn: ít lần bấm hơn để điền nhiều tour; một lần xác nhận nhầm chạm nhiều tour hơn trước khi có người "
            "thấy (mỗi lần xác nhận vẫn hoàn tác được cả lô từ nhật ký).",
            "Thấp hơn: xác nhận nhầm thì ít tour bị ảnh hưởng; điền cả danh mục lớn cần nhiều lần xác nhận hơn.",
            "Đổi khi danh mục lớn lên hoặc nhân viên muốn từng bước nhỏ hơn. Áp dụng cho lần xác nhận kế tiếp; DMC "
            "nhân viên đã đặt cho tour không bao giờ bị ghi đè dù con số là bao nhiêu.",
            "Giá trị ban đầu 500 tour: lần điền danh mục đầu tiên cần hai lần xác nhận.",
        ),
    ),
}
