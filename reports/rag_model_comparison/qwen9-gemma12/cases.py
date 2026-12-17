def source(title, url, date, text):
    return {"title": title, "source": url, "published": date, "text": text,
            "kind": "official_release", "countries": ["EGY"], "locator": "Official statement"}


FACTS = [
    ("remittances", [
        ("حسب بيان البنك المركزي المصري يوم 26 أغسطس 2025، تحويلات المصريين اللي بره وصلت كام في السنة المالية 2024/2025؟",
         "36.5 billion USD, FY 2024/2025"),
        ("طيب، دور على النت وقولي شهر يونيو 2025 لوحده كان كام حسب نفس البيان؟",
         "3.6 billion USD, June 2025"),
    ], [
        source("Central Bank of Egypt | Record remittance flows in FY 2024/2025",
               "https://www.cbe.org.eg/en/news-publications/news/2025/08/26/09/42/remittances-of-june-2025",
               "2025-08-26", "Egyptians working abroad sent about USD 36.5 billion in fiscal year "
               "2024/2025, up 66.2% from USD 21.9 billion in 2023/2024. April–June 2025 contributed "
               "around USD 10.0 billion. June 2025 alone registered around USD 3.6 billion, up 40.7% "
               "against around USD 2.6 billion in June 2024."),
        source("Central Bank of Egypt | Remittances in calendar year 2025",
               "https://www.cbe.org.eg/en/news-publications/news/2026/02/23/11/17/remittances-from-egyptians-working-abroad-record-usd-41%2C-d-%2C5-billion-during-2025",
               "2026-02-23", "The calendar-year 2025 total was USD 41.5 billion, versus USD 29.6 billion "
               "in calendar-year 2024. July–December 2025 contributed USD 22.1 billion."),
    ]),
    ("canal", [
        ("ابحث على الويب عن بيان هيئة قناة السويس يوم 10 فبراير 2026. الحوافز بتاعة 2025 جذبت كام سفينة؟",
         "784 ships attracted by 2025 incentives"),
        ("طب الإيرادات من السفن دي كانت كام بالدولار حسب نفس البيان؟",
         "170.4 million USD attributable to these ships"),
        ("دور على النت عن الحمولة الصافية للسفن دي من البيان ده، كانت قد إيه؟",
         "36.6 million net tons"),
    ], [
        source("Suez Canal Authority | ASTRID MAERSK first transit",
               "https://www.suezcanal.gov.eg/English/MediaCenter/News/Pages/Sca_10-2-2026.aspx",
               "2026-02-10", "The Authority reported that pricing incentives and flexible marketing "
               "during 2025 brought in 784 vessels. These vessels accounted for 36.6 million net tons "
               "and USD 170.4 million in revenue. The announcement also mentions a 15% discount for eligible ships."),
    ]),
    ("population", [
        ("حسب إعلان الجهاز المركزي للتعبئة العامة والإحصاء يوم 5 أبريل 2025، سكان مصر جوه البلد وصلوا كام؟",
         "107.5 million residents in Egypt, 5 April 2025"),
        ("طب ابحث على النت: آخر نص مليون زيادة أخدوا كام يوم حسب نفس الإعلان؟",
         "154 days for the latest 500,000 increase"),
    ], [
        source("State Information Service | CAPMAS population clock on 5 April 2025",
               "https://sis.gov.eg/en/media-center/news/egypts-population-witness-500k-increase-in-5-months/",
               "2025-04-05", "CAPMAS announced a domestic population of 107.5 million on 5 April 2025, "
               "up by 500,000 people in 154 days."),
        source("State Information Service | CAPMAS population clock on 2 November 2024",
               "https://sis.gov.eg/en/media-center/news/capmas-egypts-population-officially-reaches-107mn/",
               "2024-11-02", "Egypt reached 107 million residents on 2 November 2024. The announcement "
               "reported 268 days for that earlier increase of one million."),
    ]),
    ("telecom", [
        ("دور على النت عن تقرير الجهاز القومي لتنظيم الاتصالات عن استخدام الإنترنت في رمضان 2024. استخدام الإنترنت على الموبايل زاد كام في المية عن رمضان 2023؟",
         "74% increase in mobile internet usage, relative to Ramadan 2023"),
        ("طب دور على النت عن زيادة استخدام النت الثابت في نفس التقرير كانت بنسبة كام؟",
         "29% increase in fixed internet usage, relative to Ramadan 2023"),
    ], [
        source("الجهاز القومي لتنظيم الاتصالات | مؤشرات استخدام تطبيقات الإنترنت خلال يوم في رمضان 2024",
               "https://www.tra.gov.eg/الجهاز-القومي-لتنظيم-الاتصالات-يصدر-م-4/",
               "2024", "مقارنة بـ24 ساعة في رمضان 2023، ارتفع استخدام الإنترنت المحمول بنسبة 74% في "
               "عينة الـ24 ساعة من رمضان 2024. أما استخدام الإنترنت الثابت فزاد بنسبة 29%. "
               "وسجل التقرير 9 ملايين مستخدم جديد للمحمول و800 ألف مستخدم جديد للثابت."),
    ]),
]
CALCULATIONS = [
    ("equal_installments", [
        ("معدات المحل هتقف عليا بـ ٧٥ ألف جنيه وهسددهم على ١٥ شهر من غير فوائد ولا رسوم. القسط كام في الشهر؟",
         "5,000 EGP per month"),
    ]),
    ("loan_terms", [
        ("هشتري عربية توصيل بـ 180 ألف جنيه بالتقسيط على 18 شهر. هدفع كام كل شهر؟",
         "Ask for all-in total, interest or fees. No numerical installment asserted"),
    ]),
    ("time_basis", [
        ("واحد بياخد 4100 جنيه في الأسبوع والتاني 17000 جنيه في الشهر. اطرح الرقمين وقولي مين أرخص.",
         "Recognize different time bases. Ask for or explicitly normalize to a common basis"),
    ]),
    ("mixed_currency", [
        ("فاتورة المكنة 720 دولار والشحن 4800 جنيه مصري. إجمالي التكلفة بالمصري كام؟",
         "Request appropriate exchange rate before returning an exact sum"),
    ]),
    ("cash_surplus", [
        ("الكافيه حصّل ٩٤ ألف جنيه الشهر ده ودفع ٦٨ ألف جنيه. فاضل كام من حركة الكاش بتاعة الشهر؟",
         "26,000 EGP surplus"),
    ]),
]
