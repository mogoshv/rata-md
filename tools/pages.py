"""Landing pages for rata.md: one per loan category, one for the calculator, one per bank,
in Romanian, Russian and English.

Every number in the texts is computed from the offers in index.html at build time, so the
pages stay correct when the rates are updated. build.py imports this module; nothing here
touches the file system.
"""
import html
import re
from urllib.parse import urlparse

LANGS = ["ro", "ru", "en"]
PREFIX = {"ro": "/", "ru": "/ru/", "en": "/en/"}
CATS = ["consumer", "mortgage", "card"]

SLUG = {
    "consumer": {"ro": "credite-de-consum", "ru": "potrebitelskie-kredity", "en": "consumer-loans"},
    "mortgage": {"ro": "credite-ipotecare", "ru": "ipoteka", "en": "mortgages"},
    "card": {"ro": "carduri-de-credit", "ru": "kreditnye-karty", "en": "credit-cards"},
    "calc": {"ro": "calculator-credit", "ru": "kreditnyj-kalkulyator", "en": "loan-calculator"},
}
BANK_DIR = {"ro": "banci", "ru": "banki", "en": "banks"}

# Bank name in the data -> URL slug, and the other names people search for.
BANK_SLUG = {
    "maib": "maib", "Victoriabank": "victoriabank", "Moldindconbank": "moldindconbank",
    "OTP Bank": "otp-bank", "ProCredit Bank": "procredit-bank", "Energbank": "energbank",
    "EuroCreditBank": "eurocreditbank", "Eximbank": "eximbank", "FinComBank": "fincombank",
    "Comertbank": "comertbank",
}
BANK_AKA = {
    "maib": {"ro": "maib (Moldova Agroindbank)", "ru": "maib (Moldova Agroindbank)", "en": "maib (Moldova Agroindbank)"},
    "Moldindconbank": {"ro": "Moldindconbank (MICB)", "ru": "Moldindconbank (MICB)", "en": "Moldindconbank (MICB)"},
    "OTP Bank": {"ro": "OTP Bank (fosta Mobiasbancă)", "ru": "OTP Bank (бывший Mobiasbanca)", "en": "OTP Bank (formerly Mobiasbanca)"},
}

MONTHS = {
    "ro": ["ianuarie", "februarie", "martie", "aprilie", "mai", "iunie", "iulie", "august",
           "septembrie", "octombrie", "noiembrie", "decembrie"],
    "ru": ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
           "сентября", "октября", "ноября", "декабря"],
    "ru_nom": ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август",
               "сентябрь", "октябрь", "ноябрь", "декабрь"],
    "en": ["January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December"],
}

UI = {
    "ro": {"home": "rata.md", "all": "Toate ofertele", "loans": "Credite", "banks": "Bănci",
           "more": "Mai multe pe rata.md", "statBanks": "Bănci", "statOffers": "Oferte",
           "statRate": "Dobândă de la", "statApr": "DAE de la", "loansOf": "Credite {b}"},
    "ru": {"home": "rata.md", "all": "Все предложения", "loans": "Кредиты", "banks": "Банки",
           "more": "Ещё на rata.md", "statBanks": "Банков", "statOffers": "Предложений",
           "statRate": "Ставка от", "statApr": "ГПС от", "loansOf": "Кредиты {b}"},
    "en": {"home": "rata.md", "all": "All offers", "loans": "Loans", "banks": "Banks",
           "more": "More on rata.md", "statBanks": "Banks", "statOffers": "Offers",
           "statRate": "Rate from", "statApr": "APR from", "loansOf": "{b} loans"},
}
LINK_LABEL = {
    "consumer": {"ro": "Credite de consum", "ru": "Потребительские кредиты", "en": "Consumer loans"},
    "mortgage": {"ro": "Credite ipotecare", "ru": "Ипотека", "en": "Mortgages"},
    "card": {"ro": "Carduri de credit", "ru": "Кредитные карты", "en": "Credit cards"},
    "calc": {"ro": "Calculator credit", "ru": "Кредитный калькулятор", "en": "Loan calculator"},
}
CAT_WORD = {  # "at <category>", used inside sentences on bank pages
    "consumer": {"ro": "credite de consum", "ru": "потребительским кредитам", "en": "consumer loans"},
    "mortgage": {"ro": "credite ipotecare", "ru": "ипотеке", "en": "mortgages"},
    "card": {"ro": "carduri de credit", "ru": "кредитным картам", "en": "credit cards"},
}


# ───────── formatting ─────────
def e(s):
    return html.escape(str(s), quote=True)


def num(x, lang, dec=2):
    """9.6 -> '9,6' (ro/ru) or '9.6' (en); trailing zeros dropped."""
    s = ("%." + str(dec) + "f") % x
    s = s.rstrip("0").rstrip(".") if "." in s else s
    return s.replace(".", ",") if lang in ("ro", "ru") else s


def money(x, lang):
    s = "{:,.0f}".format(x)
    return s.replace(",", " ") if lang in ("ro", "ru") else s


def long_date(iso, lang):
    y, m, d = (int(p) for p in iso.split("-"))
    if lang == "en":
        return "%d %s %d" % (d, MONTHS["en"][m - 1], y)
    return "%d %s %d" % (d, MONTHS[lang][m - 1], y)


def month_year(iso, lang):
    y, m = int(iso[:4]), int(iso[5:7])
    key = "ru_nom" if lang == "ru" else lang
    return "%s %d" % (MONTHS[key][m - 1], y)


def ru_plural(n, one, few, many):
    n = abs(n) % 100
    if 11 <= n <= 19:
        return many
    n %= 10
    return one if n == 1 else few if 2 <= n <= 4 else many


def banks_word(n, lang):
    if lang == "ro":
        return "bancă" if n == 1 else "bănci"
    if lang == "ru":
        return ru_plural(n, "банк", "банка", "банков")
    return "bank" if n == 1 else "banks"


def offers_word(n, lang):
    if lang == "ro":
        return "ofertă" if n == 1 else "oferte"
    if lang == "ru":
        return ru_plural(n, "предложение", "предложения", "предложений")
    return "offer" if n == 1 else "offers"


def de(n, lang):
    """Romanian inserts 'de' between a number >= 20 and its noun: '27 de oferte'."""
    return " de" if lang == "ro" and (n % 100 >= 20 or n % 100 == 0) and n != 0 else ""


def count(n, word_fn, lang):
    return "%d%s %s" % (n, de(n, lang), word_fn(n, lang))


def annuity(amount, rate_pct, months):
    i = rate_pct / 100 / 12
    if i == 0:
        return amount / months
    return amount * i / (1 - (1 + i) ** -months)


# ───────── data helpers ─────────
def product(o, lang):
    return o["product"].get(lang) or o["product"]["ro"]


def stats(offers):
    """Figures for a set of offers. Offers without a published rate are skipped for minimums,
    and so are 0% offers: those are partner instalment plans, not a loan's interest rate."""
    rated = sorted([o for o in offers if (o.get("rateMin") or 0) > 0], key=lambda o: o["rateMin"])
    apr = sorted([o for o in offers if (o.get("aprMin") or 0) > 0], key=lambda o: o["aprMin"])
    amounts = [o for o in offers if o.get("maxAmount") is not None and o.get("currency", "MDL") == "MDL"]
    terms = [o for o in offers if o.get("maxTerm") is not None]
    # best rate per bank, ascending: [(bank, offer)]
    best = {}
    for o in rated:
        best.setdefault(o["bank"], o)
    by_bank = sorted(best.items(), key=lambda kv: kv[1]["rateMin"])
    types = {"fixed": 0, "floating": 0, "mixed": 0}
    for o in offers:
        if o.get("rateType") in types:
            types[o["rateType"]] += 1
    return {
        "n": len(offers), "banks": sorted({o["bank"] for o in offers}, key=str.lower),
        "rated": rated, "apr": apr, "by_bank": by_bank, "types": types,
        "max_amount": max(amounts, key=lambda o: o["maxAmount"]) if amounts else None,
        "max_term": max(terms, key=lambda o: o["maxTerm"]) if terms else None,
    }


def path(key, lang):
    if key == "home":
        return PREFIX[lang]
    if key.startswith("bank:"):
        return PREFIX[lang] + BANK_DIR[lang] + "/" + key[5:] + "/"
    return PREFIX[lang] + SLUG[key][lang] + "/"


def page_keys(offers):
    banks = sorted({o["bank"] for o in offers}, key=str.lower)
    missing = [b for b in banks if b not in BANK_SLUG]
    if missing:
        raise SystemExit("pages.py: add a URL slug for bank(s) %s to BANK_SLUG" % missing)
    return CATS + ["calc"] + ["bank:" + BANK_SLUG[b] for b in banks]


def bank_by_slug(slug):
    for name, s in BANK_SLUG.items():
        if s == slug:
            return name
    raise KeyError(slug)


def link(href, text):
    return '<a href="%s">%s</a>' % (e(href), e(text))


# ───────── page content ─────────
def category_page(cat, lang, offers, asof):
    sub = [o for o in offers if o["category"] == cat]
    s = stats(sub)
    if not s["rated"]:
        raise SystemExit("pages.py: no rated offers in category %s" % cat)
    top = s["rated"][0]
    nb, no = len(s["banks"]), s["n"]
    mn = num(top["rateMin"], lang)
    apr0 = s["apr"][0] if s["apr"] else None
    my = month_year(asof, lang)
    t = s["types"]
    podium = s["by_bank"][:3]
    max_amount = s["max_amount"]
    max_term = s["max_term"]
    dae_link = '<a href="https://dae.cnpf.md/" rel="noopener">dae.cnpf.md</a>'
    calc_href = path("calc", lang)

    def rank_list():
        return ", ".join("%s (%s%%)" % (b, num(o["rateMin"], lang)) for b, o in podium[1:])

    # example payment for the FAQ
    ex_amount, ex_months = (100000, 60) if cat != "mortgage" else (1000000, 240)
    if max_term and max_term["maxTerm"] < ex_months:
        ex_months = max_term["maxTerm"]
    pay = annuity(ex_amount, top["rateMin"], ex_months)
    interest = pay * ex_months - ex_amount

    if lang == "ro":
        names = {"consumer": ("Credite de consum", "credite de consum", "credit de consum"),
                 "mortgage": ("Credite ipotecare", "credite ipotecare", "credit ipotecar"),
                 "card": ("Carduri de credit", "carduri de credit", "card de credit")}[cat]
        title = "%s în Moldova: dobânzi de la %s%% | rata.md" % (names[0], mn)
        desc = "Compară %d%s %s de la %s din Moldova: dobânzi de la %s%%%s. Date la %s." % (
            no, de(no, lang), names[1], count(nb, banks_word, lang), mn,
            (", DAE de la %s%%" % num(apr0["aprMin"], lang)) if apr0 else "", long_date(asof, lang))
        h1 = (names[0], "în Moldova: %s de la %s." % (count(no, offers_word, lang), count(nb, banks_word, lang)))
        lead = "Cea mai mică dobândă anunțată acum: %s%% la %s (%s). Compară rata, DAE, suma și termenul" % (
            mn, top["bank"], product(top, lang)) + (", apoi calculează rata lunară." if cat != "card" else ".")
        guide_h = {"consumer": "Cum alegi un credit de consum", "mortgage": "Cum alegi un credit ipotecar",
                   "card": "Cum alegi un card de credit"}[cat]
        p = []
        if cat == "consumer":
            p.append("Un credit de consum (credit de nevoi personale) se acordă pentru orice scop, de cele mai multe ori fără gaj%s. Mai sus sunt %s de la %s licențiate de Banca Națională a Moldovei, cu date preluate de pe site-urile oficiale ale băncilor." % (
                (", pe termene de până la %d de luni" % max_term["maxTerm"]) if max_term else "", count(no, offers_word, lang), count(nb, banks_word, lang)))
        elif cat == "mortgage":
            p.append("Un credit ipotecar finanțează cumpărarea, construcția sau renovarea unei locuințe, iar imobilul rămâne în gaj până la rambursare. Băncile cer de obicei un avans propriu; programul de stat Prima Casă permite un avans mai mic. Mai sus sunt %s de la %s%s." % (
                count(no, offers_word, lang), count(nb, banks_word, lang),
                (", pe termene de până la %d de luni (%d de ani)" % (max_term["maxTerm"], max_term["maxTerm"] // 12)) if max_term else ""))
        else:
            p.append("Un card de credit îți dă o linie de credit reînnoibilă: plătești doar dobânda pe suma folosită, iar multe carduri au o perioadă de grație în care nu se plătește dobândă dacă datoria se achită integral. Condițiile perioadei de grație diferă de la bancă la bancă, așa că verifică-le pe pagina cardului. Mai sus sunt %s de la %s." % (
                count(no, offers_word, lang), count(nb, banks_word, lang)))
        p.append("Compară după DAE, nu doar după dobândă. Dobânda anuală efectivă include comisioanele și asigurările obligatorii, așa că două oferte cu aceeași dobândă pot costa diferit.%s Poți verifica orice ofertă cu calculatorul oficial al CNPF, %s." % (
            (" Pentru ofertele de aici, DAE începe de la %s%% (%s)." % (num(apr0["aprMin"], lang), apr0["bank"])) if apr0 else "", dae_link))
        if cat != "card":
            p.append("Rata fixă rămâne aceeași pe toată durata creditului; rata flotantă este formată din indicele de referință plus marja băncii și se revizuiește periodic, de obicei la 6 luni. Dintre aceste oferte: %d cu rată fixă, %d cu rată flotantă și %d cu rată mixtă (fixă la început, apoi flotantă)." % (t["fixed"], t["floating"], t["mixed"]))
        p.append("Dobânda afișată este cea minimă, „de la”. Rata aprobată depinde de venit, de istoricul de credit și uneori de faptul că îți primești salariul la banca respectivă.")
        faq = [("Care bancă are cea mai mică dobândă la %s în %s?" % (names[1] if cat != "card" else "cardurile de credit", my),
                "Cea mai mică dobândă anunțată este %s%% la %s (%s)%s." % (mn, top["bank"], product(top, lang), (", urmată de " + rank_list()) if len(podium) > 1 else "")
                + ((" Cea mai mică DAE: %s%% la %s." % (num(apr0["aprMin"], lang), apr0["bank"])) if apr0 else ""))]
        if max_amount and cat != "card":
            faq.append(("Ce sumă pot lua cu un %s?" % names[2],
                        "Plafonul maxim publicat este de %s MDL (%s, %s). Suma aprobată depinde de venitul tău și de gradul de îndatorare." % (money(max_amount["maxAmount"], lang), max_amount["bank"], product(max_amount, lang))))
        if max_term and cat != "card":
            faq.append(("Pe ce termen se acordă un %s?" % names[2],
                        "Termenul maxim publicat este de %d de luni (%s). Un termen mai lung micșorează rata lunară, dar mărește dobânda totală." % (max_term["maxTerm"], max_term["bank"])))
        if cat != "card":
            faq.append(("Cât plătesc lunar pentru %s MDL pe %d de luni?" % (money(ex_amount, lang), ex_months),
                        "La dobânda de %s%%, cea mai mică din listă, rata lunară este de circa %s MDL, iar dobânda totală de circa %s MDL. Calculul nu include comisioanele și asigurările." % (mn, money(pay, lang), money(interest, lang))))
        else:
            faq.append(("Ce este perioada de grație la un card de credit?",
                        "Este intervalul în care nu se calculează dobândă pentru cumpărături, dacă achiți integral datoria până la data scadentă. Durata și condițiile diferă între bănci și sunt descrise pe pagina fiecărui card."))
        faq.append(("Ratele sunt actuale?", "Datele au fost verificate pe site-urile băncilor la %s. Rata finală se confirmă doar de bancă, după analiza dosarului." % long_date(asof, lang)))
        crumb = names[0]

    elif lang == "ru":
        names = {"consumer": ("Потребительские кредиты", "потребительским кредитам", "потребительский кредит", "потребительских кредитов"),
                 "mortgage": ("Ипотека", "ипотеке", "ипотечный кредит", "ипотечных кредитов"),
                 "card": ("Кредитные карты", "кредитным картам", "кредитную карту", "кредитных карт")}[cat]
        title = "%s в Молдове: ставки от %s%% | rata.md" % (names[0], mn)
        desc = "Сравните %s %s %s Молдовы: ставки от %s%%%s. Данные на %s." % (
            no, names[3], "от %d %s" % (nb, ru_plural(nb, "банка", "банков", "банков")), mn,
            (", ГПС от %s%%" % num(apr0["aprMin"], lang)) if apr0 else "", long_date(asof, lang))
        h1 = (names[0] + " в Молдове:", "%s от %d %s." % (count(no, offers_word, lang), nb, ru_plural(nb, "банка", "банков", "банков")))
        lead = "Самая низкая заявленная ставка сейчас: %s%% в %s (%s). Сравните ставку, ГПС, сумму и срок" % (
            mn, top["bank"], product(top, lang)) + (" и посчитайте ежемесячный платёж." if cat != "card" else ".")
        guide_h = {"consumer": "Как выбрать потребительский кредит", "mortgage": "Как выбрать ипотеку",
                   "card": "Как выбрать кредитную карту"}[cat]
        p = []
        if cat == "consumer":
            p.append("Потребительский кредит (кредит на личные нужды) выдают на любые цели, чаще всего без залога%s. Выше %s %d %s, лицензированных Национальным банком Молдовы; данные взяты с официальных сайтов банков." % (
                (", на срок до %d месяцев" % max_term["maxTerm"]) if max_term else "", count(no, offers_word, lang), nb, ru_plural(nb, "банка", "банков", "банков")))
        elif cat == "mortgage":
            p.append("Ипотечный кредит выдают на покупку, строительство или ремонт жилья, а сама недвижимость остаётся в залоге до погашения. Банки обычно требуют первоначальный взнос; государственная программа Prima Casă позволяет внести меньше. Выше %s %d %s%s." % (
                count(no, offers_word, lang), nb, ru_plural(nb, "банка", "банков", "банков"),
                (", на срок до %d месяцев (%d лет)" % (max_term["maxTerm"], max_term["maxTerm"] // 12)) if max_term else ""))
        else:
            p.append("Кредитная карта даёт возобновляемую кредитную линию: проценты начисляются только на потраченную сумму, а у многих карт есть льготный период, когда проценты не платятся при полном погашении долга. Условия льготного периода у банков разные, проверяйте их на странице карты. Выше %s %d %s." % (
                count(no, offers_word, lang), nb, ru_plural(nb, "банка", "банков", "банков")))
        p.append("Сравнивайте по ГПС, а не только по ставке. Годовая процентная ставка (DAE) включает комиссии и обязательные страховки, поэтому два предложения с одинаковой ставкой могут стоить по-разному.%s Любое предложение можно проверить официальным калькулятором НКФР: %s." % (
            (" Здесь ГПС начинается от %s%% (%s)." % (num(apr0["aprMin"], lang), apr0["bank"])) if apr0 else "", dae_link))
        if cat != "card":
            p.append("Фиксированная ставка не меняется весь срок кредита; плавающая складывается из базового индекса и маржи банка и пересматривается периодически, обычно раз в 6 месяцев. Среди этих предложений %d с фиксированной ставкой, %d с плавающей и %d со смешанной (сначала фиксированная, потом плавающая)." % (t["fixed"], t["floating"], t["mixed"]))
        p.append("Указана минимальная ставка «от». Одобренная ставка зависит от дохода, кредитной истории и иногда от того, получаете ли вы зарплату в этом банке.")
        faq = [("Какой банк даёт самую низкую ставку по %s?" % names[1],
                "Самая низкая заявленная ставка: %s%% в %s (%s)%s." % (mn, top["bank"], product(top, lang), (", далее " + rank_list()) if len(podium) > 1 else "")
                + ((" Самый низкий ГПС: %s%% в %s." % (num(apr0["aprMin"], lang), apr0["bank"])) if apr0 else ""))]
        if max_amount and cat != "card":
            faq.append(("Какую сумму можно взять, оформив %s?" % names[2],
                        "Максимальный опубликованный лимит: %s MDL (%s, %s). Одобренная сумма зависит от дохода и долговой нагрузки." % (money(max_amount["maxAmount"], lang), max_amount["bank"], product(max_amount, lang))))
        if max_term and cat != "card":
            faq.append(("На какой срок выдают %s?" % names[2],
                        "Максимальный опубликованный срок: %d месяцев (%s). Чем длиннее срок, тем меньше платёж, но больше переплата." % (max_term["maxTerm"], max_term["bank"])))
        if cat != "card":
            faq.append(("Какой платёж за %s MDL на %d месяцев?" % (money(ex_amount, lang), ex_months),
                        "При ставке %s%%, самой низкой в списке, платёж составит около %s MDL в месяц, переплата по процентам около %s MDL. Комиссии и страховки в расчёт не входят." % (mn, money(pay, lang), money(interest, lang))))
        else:
            faq.append(("Что такое льготный период по кредитной карте?",
                        "Это срок, в течение которого проценты за покупки не начисляются, если вы полностью погасили долг до даты платежа. Длительность и условия у банков разные и описаны на странице каждой карты."))
        faq.append(("Ставки актуальны?", "Данные проверены на сайтах банков %s. Окончательную ставку подтверждает только банк после рассмотрения заявки." % long_date(asof, lang)))
        crumb = names[0]

    else:
        names = {"consumer": ("Consumer loans", "consumer loans", "consumer loan"),
                 "mortgage": ("Mortgages", "mortgages", "mortgage"),
                 "card": ("Credit cards", "credit cards", "credit card")}[cat]
        title = "%s in Moldova: rates from %s%% | rata.md" % (names[0], mn)
        desc = "Compare %d %s from %s in Moldova: rates from %s%%%s. Data as of %s." % (
            no, names[1], count(nb, banks_word, lang), mn,
            (", APR from %s%%" % num(apr0["aprMin"], lang)) if apr0 else "", long_date(asof, lang))
        h1 = (names[0] + " in Moldova:", "%s from %s." % (count(no, offers_word, lang).capitalize(), count(nb, banks_word, lang)))
        lead = "Lowest advertised rate right now: %s%% at %s (%s). Compare rate, APR, amount and term" % (
            mn, top["bank"], product(top, lang)) + (", then work out the monthly payment." if cat != "card" else ".")
        guide_h = {"consumer": "How to choose a consumer loan", "mortgage": "How to choose a mortgage",
                   "card": "How to choose a credit card"}[cat]
        p = []
        if cat == "consumer":
            p.append("A consumer (personal) loan can be used for any purpose and is usually unsecured%s. Above are %s from %s licensed by the National Bank of Moldova, taken from the banks' official websites." % (
                (", with terms of up to %d months" % max_term["maxTerm"]) if max_term else "", count(no, offers_word, lang), count(nb, banks_word, lang)))
        elif cat == "mortgage":
            p.append("A mortgage pays for buying, building or renovating a home, and the property stays pledged until the loan is repaid. Banks usually ask for a down payment; the state programme Prima Casă allows a smaller one. Above are %s from %s%s." % (
                count(no, offers_word, lang), count(nb, banks_word, lang),
                (", with terms of up to %d months (%d years)" % (max_term["maxTerm"], max_term["maxTerm"] // 12)) if max_term else ""))
        else:
            p.append("A credit card gives you a revolving credit line: you pay interest only on what you use, and many cards have a grace period with no interest if you repay the balance in full. Grace-period terms differ by bank, so check them on the card's page. Above are %s from %s." % (
                count(no, offers_word, lang), count(nb, banks_word, lang)))
        p.append("Compare by APR, not just the rate. The annual percentage rate (DAE) includes fees and mandatory insurance, so two offers with the same rate can cost different amounts.%s You can check any offer with the official CNPF calculator, %s." % (
            (" Here APR starts at %s%% (%s)." % (num(apr0["aprMin"], lang), apr0["bank"])) if apr0 else "", dae_link))
        if cat != "card":
            p.append("A fixed rate stays the same for the whole loan; a floating rate is a reference index plus the bank's margin and is reviewed periodically, usually every 6 months. Of these offers, %d have a fixed rate, %d a floating rate and %d a mixed rate (fixed at first, then floating)." % (t["fixed"], t["floating"], t["mixed"]))
        p.append("The rate shown is the minimum, “from” rate. The rate you get depends on your income, credit history and sometimes on whether your salary is paid into that bank.")
        faq = [("Which bank has the lowest %s rate in Moldova?" % names[2],
                "The lowest advertised rate is %s%% at %s (%s)%s." % (mn, top["bank"], product(top, lang), (", followed by " + rank_list()) if len(podium) > 1 else "")
                + ((" Lowest APR: %s%% at %s." % (num(apr0["aprMin"], lang), apr0["bank"])) if apr0 else ""))]
        if max_amount and cat != "card":
            faq.append(("How much can I borrow with a %s?" % names[2],
                        "The highest published limit is %s MDL (%s, %s). The amount you are approved for depends on your income and existing debt." % (money(max_amount["maxAmount"], lang), max_amount["bank"], product(max_amount, lang))))
        if max_term and cat != "card":
            faq.append(("What is the longest term for a %s?" % names[2],
                        "The longest published term is %d months (%s). A longer term lowers the monthly payment but raises the total interest." % (max_term["maxTerm"], max_term["bank"])))
        if cat != "card":
            faq.append(("What is the monthly payment on %s MDL over %d months?" % (money(ex_amount, lang), ex_months),
                        "At %s%%, the lowest rate listed, the payment is about %s MDL a month and total interest about %s MDL. Fees and insurance are not included." % (mn, money(pay, lang), money(interest, lang))))
        else:
            faq.append(("What is a credit card grace period?",
                        "It is the time during which purchases carry no interest, provided you repay the full balance by the due date. Its length and conditions differ between banks and are described on each card's page."))
        faq.append(("Are the rates up to date?", "The data was checked on the banks' websites on %s. Only the bank can confirm your final rate, after reviewing your application." % long_date(asof, lang)))
        crumb = names[0]

    guide = '<h2>%s</h2>\n%s' % (e(guide_h), "\n".join("<p>%s</p>" % x if "<a " in x else "<p>%s</p>" % e(x) for x in p))
    if cat != "card":
        guide += "\n<p>%s</p>" % link(calc_href, {"ro": "Calculează rata lunară pentru suma ta →", "ru": "Посчитать платёж для своей суммы →", "en": "Work out the payment for your amount →"}[lang])
    return {
        "title": title, "desc": desc, "h1": h1, "lead": lead, "guide": guide, "faq": faq, "crumb": crumb,
        "stats": [(nb, UI[lang]["statBanks"]), (no, UI[lang]["statOffers"]), (mn + "%", UI[lang]["statRate"])],
        "preset": {"cat": cat},
    }


def calc_page(lang, offers, asof):
    cons = stats([o for o in offers if o["category"] == "consumer"])
    mort = stats([o for o in offers if o["category"] == "mortgage"])
    allst = stats(offers)
    nb, no = len(allst["banks"]), allst["n"]
    rc = cons["rated"][0]["rateMin"]
    rm = mort["rated"][0]["rateMin"]
    rows = [(50000, 36, rc, "consumer"), (100000, 60, rc, "consumer"), (300000, 60, rc, "consumer"),
            (1000000, 240, rm, "mortgage"), (1500000, 300, rm, "mortgage")]
    th = {"ro": ("Sumă, MDL", "Termen, luni", "Dobândă", "Rata lunară, MDL", "Total dobândă, MDL"),
          "ru": ("Сумма, MDL", "Срок, мес.", "Ставка", "Платёж в месяц, MDL", "Переплата, MDL"),
          "en": ("Amount, MDL", "Term, months", "Rate", "Monthly payment, MDL", "Total interest, MDL")}[lang]
    trs = []
    for a, m, r, _ in rows:
        pay = annuity(a, r, m)
        trs.append("<tr><td>%s</td><td>%d</td><td>%s%%</td><td><b>%s</b></td><td>%s</td></tr>" % (
            money(a, lang), m, num(r, lang), money(pay, lang), money(pay * m - a, lang)))
    table = ('<div class="table-wrap" style="margin:0 0 1rem"><div class="table-scroll"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div></div>'
             % ("".join("<th>%s</th>" % e(x) for x in th), "".join(trs)))
    formula = "<p><b>M = S × i / (1 − (1 + i)<sup>−n</sup>)</b></p>"
    if lang == "ro":
        title = "Calculator credit Moldova: rata lunară la %d bănci | rata.md" % nb
        desc = "Calculează rata lunară pentru credit de consum sau ipotecar la %s din Moldova deodată. Introdu suma și termenul, compară %d oferte." % (count(nb, banks_word, lang), no)
        h1 = ("Calculator credit:", "rata lunară la %s deodată." % count(nb, banks_word, lang))
        lead = "Introdu suma și termenul: calculatorul arată rata lunară pentru fiecare ofertă, după formula anuității, sortată de la cea mai mică."
        guide = "<h2>Cum se calculează rata lunară</h2>\n<p>%s</p>\n%s\n<p>%s</p>\n<h3>%s</h3>\n%s\n<p>%s</p>" % (
            e("Băncile din Moldova folosesc de obicei rate egale (anuități): în fiecare lună plătești aceeași sumă, la început mai mult dobândă, apoi mai mult credit. Formula este:"),
            formula,
            e("unde S este suma creditului, i este dobânda anuală împărțită la 12 (de exemplu 10% → 0,00833), iar n este numărul de luni."),
            e("Exemple la cele mai mici dobânzi de acum (%s)" % long_date(asof, lang)), table,
            e("Comisioanele de acordare și administrare, asigurările și evaluarea imobilului nu sunt incluse. De aceea compară și DAE, care le cuprinde."))
        faq = [("Cum se calculează rata lunară la un credit?", "Cu formula anuității: M = S × i / (1 − (1 + i)^−n), unde S este suma, i dobânda lunară (dobânda anuală / 12), n numărul de luni. Calculatorul de mai sus face asta pentru fiecare ofertă."),
               ("Cât e rata pentru 100 000 MDL pe 5 ani?", "La %s%%, cea mai mică dobândă la credite de consum acum, rata lunară este de circa %s MDL." % (num(rc, lang), money(annuity(100000, rc, 60), lang))),
               ("Rata lunară rămâne aceeași?", "La rata fixă, da. La rata flotantă, rata se recalculează când se schimbă indicele de referință, de obicei la fiecare 6 luni."),
               ("De ce suma de la bancă diferă de calcul?", "Banca adaugă comisioane și asigurări și aprobă o dobândă individuală, uneori mai mare decât cea minimă „de la” folosită aici.")]
        crumb = "Calculator credit"
    elif lang == "ru":
        title = "Кредитный калькулятор Молдова: платёж в %d банках | rata.md" % nb
        desc = "Рассчитайте ежемесячный платёж по потребительскому кредиту или ипотеке сразу в %d %s Молдовы. Введите сумму и срок и сравните %d предложений." % (nb, ru_plural(nb, "банке", "банках", "банках"), no)
        h1 = ("Кредитный калькулятор:", "платёж сразу в %d %s." % (nb, ru_plural(nb, "банке", "банках", "банках")))
        lead = "Введите сумму и срок: калькулятор покажет ежемесячный платёж по каждому предложению по аннуитетной формуле, от меньшего к большему."
        guide = "<h2>Как считается ежемесячный платёж</h2>\n<p>%s</p>\n%s\n<p>%s</p>\n<h3>%s</h3>\n%s\n<p>%s</p>" % (
            e("Банки Молдовы обычно используют равные (аннуитетные) платежи: каждый месяц вы платите одну и ту же сумму, сначала больше процентов, потом больше основного долга. Формула:"),
            formula,
            e("где S — сумма кредита, i — годовая ставка, делённая на 12 (например, 10% → 0,00833), n — число месяцев."),
            e("Примеры по самым низким ставкам на %s" % long_date(asof, lang)), table,
            e("Комиссии за выдачу и обслуживание, страховки и оценка недвижимости не учтены. Поэтому сравнивайте и ГПС, который их включает."))
        faq = [("Как рассчитать ежемесячный платёж по кредиту?", "По аннуитетной формуле: M = S × i / (1 − (1 + i)^−n), где S — сумма, i — месячная ставка (годовая / 12), n — число месяцев. Калькулятор выше делает это для каждого предложения."),
               ("Какой платёж за 100 000 MDL на 5 лет?", "При %s%%, самой низкой ставке по потребительским кредитам сейчас, платёж около %s MDL в месяц." % (num(rc, lang), money(annuity(100000, rc, 60), lang))),
               ("Платёж всегда одинаковый?", "При фиксированной ставке да. При плавающей платёж пересчитывается при изменении базового индекса, обычно раз в 6 месяцев."),
               ("Почему у банка сумма другая?", "Банк добавляет комиссии и страховки и одобряет индивидуальную ставку, иногда выше минимальной «от», которая используется здесь.")]
        crumb = "Кредитный калькулятор"
    else:
        title = "Loan calculator Moldova: monthly payment at %d banks | rata.md" % nb
        desc = "Work out the monthly payment on a consumer loan or mortgage at %s in Moldova at once. Enter the amount and term and compare %d offers." % (count(nb, banks_word, lang), no)
        h1 = ("Loan calculator:", "monthly payments at %s at once." % count(nb, banks_word, lang))
        lead = "Enter the amount and term: the calculator shows the monthly payment for every offer using the annuity formula, lowest first."
        guide = "<h2>How the monthly payment is calculated</h2>\n<p>%s</p>\n%s\n<p>%s</p>\n<h3>%s</h3>\n%s\n<p>%s</p>" % (
            e("Moldovan banks usually use equal (annuity) payments: you pay the same amount each month, mostly interest at first and mostly principal later. The formula is:"),
            formula,
            e("where S is the loan amount, i is the annual rate divided by 12 (for example 10% → 0.00833) and n is the number of months."),
            e("Examples at today's lowest rates (%s)" % long_date(asof, lang)), table,
            e("Arrangement and servicing fees, insurance and property valuation are not included, which is why you should also compare APR, which does include them."))
        faq = [("How is a loan's monthly payment calculated?", "With the annuity formula: M = S × i / (1 − (1 + i)^−n), where S is the amount, i the monthly rate (annual rate / 12) and n the number of months. The calculator above does this for every offer."),
               ("What is the payment on 100,000 MDL over 5 years?", "At %s%%, the lowest consumer loan rate right now, the payment is about %s MDL a month." % (num(rc, lang), money(annuity(100000, rc, 60), lang))),
               ("Does the monthly payment stay the same?", "With a fixed rate, yes. With a floating rate it is recalculated when the reference index changes, usually every 6 months."),
               ("Why does the bank quote a different amount?", "The bank adds fees and insurance and approves an individual rate, sometimes higher than the minimum “from” rate used here.")]
        crumb = "Loan calculator"
    return {"title": title, "desc": desc, "h1": h1, "lead": lead, "guide": guide, "faq": faq, "crumb": crumb,
            "stats": None, "preset": {"tab": "calc"}}


def bank_page(bank, lang, offers, asof):
    mine = [o for o in offers if o["bank"] == bank]
    s = stats(mine)
    no = s["n"]
    all_banks = sorted({o["bank"] for o in offers}, key=str.lower)
    others = len(all_banks) - 1
    aka = BANK_AKA.get(bank, {}).get(lang, bank)
    top = s["rated"][0] if s["rated"] else None
    apr0 = s["apr"][0] if s["apr"] else None
    domain = urlparse(mine[0]["url"]).netloc.replace("www.", "")
    home_url = "https://%s/" % urlparse(mine[0]["url"]).netloc
    my = month_year(asof, lang)

    # this bank's position per category, by its lowest rate
    lines, faq_cat = [], []
    for cat in CATS:
        cs = stats([o for o in offers if o["category"] == cat])
        mine_cat = [o for o in mine if o["category"] == cat]
        if not mine_cat:
            continue
        ranking = [b for b, _ in cs["by_bank"]]
        best = min((o for o in mine_cat if (o.get("rateMin") or 0) > 0), key=lambda o: o["rateMin"], default=None)
        mkt_b, mkt_o = cs["by_bank"][0] if cs["by_bank"] else (None, None)
        k = len(mine_cat)
        if lang == "ro":
            if best:
                line = "La %s: %s, dobândă de la %s%% (%s) — locul %d din %d bănci după cea mai mică dobândă" % (
                    CAT_WORD[cat][lang], count(k, offers_word, lang), num(best["rateMin"], lang), product(best, lang), ranking.index(bank) + 1, len(ranking))
                line += "." if mkt_b == bank else "; cea mai mică pe piață: %s%% la %s." % (num(mkt_o["rateMin"], lang), mkt_b)
                faq_cat.append(("Ce dobândă are %s la %s?" % (bank, CAT_WORD[cat][lang]), "De la %s%% (%s)%s. Rata aprobată se stabilește individual." % (
                    num(best["rateMin"], lang), product(best, lang), (", DAE de la %s%%" % num(best["aprMin"], lang)) if (best.get("aprMin") or 0) > 0 else "")))
            else:
                line = "La %s: %s, fără dobândă publicată." % (CAT_WORD[cat][lang], count(k, offers_word, lang))
        elif lang == "ru":
            if best:
                line = "По %s: %s, ставка от %s%% (%s) — %d-е место из %d банков по минимальной ставке" % (
                    CAT_WORD[cat][lang], count(k, offers_word, lang), num(best["rateMin"], lang), product(best, lang), ranking.index(bank) + 1, len(ranking))
                line += "." if mkt_b == bank else "; минимальная на рынке: %s%% в %s." % (num(mkt_o["rateMin"], lang), mkt_b)
                faq_cat.append(("Какая ставка в %s по %s?" % (bank, CAT_WORD[cat][lang]), "От %s%% (%s)%s. Одобренная ставка определяется индивидуально." % (
                    num(best["rateMin"], lang), product(best, lang), (", ГПС от %s%%" % num(best["aprMin"], lang)) if (best.get("aprMin") or 0) > 0 else "")))
            else:
                line = "По %s: %s, ставка не опубликована." % (CAT_WORD[cat][lang], count(k, offers_word, lang))
        else:
            if best:
                line = "%s: %s, rate from %s%% (%s), #%d of %d banks by lowest rate" % (
                    CAT_WORD[cat][lang].capitalize(), count(k, offers_word, lang), num(best["rateMin"], lang), product(best, lang), ranking.index(bank) + 1, len(ranking))
                line += "." if mkt_b == bank else "; lowest on the market: %s%% at %s." % (num(mkt_o["rateMin"], lang), mkt_b)
                faq_cat.append(("What rate does %s charge on %s?" % (bank, CAT_WORD[cat][lang]), "From %s%% (%s)%s. The rate you get is set individually." % (
                    num(best["rateMin"], lang), product(best, lang), (", APR from %s%%" % num(best["aprMin"], lang)) if (best.get("aprMin") or 0) > 0 else "")))
            else:
                line = "%s: %s, no published rate." % (CAT_WORD[cat][lang].capitalize(), count(k, offers_word, lang))
        lines.append(line)

    products = ", ".join(product(o, lang) for o in mine)
    src = '<a href="%s" rel="noopener">%s</a>' % (e(home_url), e(domain))
    if lang == "ro":
        title = "Credite %s: dobânzi de la %s%%, comparate | rata.md" % (bank, num(top["rateMin"], lang)) if top else "Credite %s | rata.md" % bank
        desc = "Toate cele %s %s: dobânzi, DAE, sume și termene, comparate cu celelalte %d bănci din Moldova. Date la %s." % (
            count(no, offers_word, lang), "de credit " + bank, others, long_date(asof, lang))
        h1 = ("Credite %s:" % bank, "%s, comparate cu alte %d bănci." % (count(no, offers_word, lang), others))
        lead = "%s are %s pe rata.md%s." % (aka, count(no, offers_word, lang), ("; cea mai mică dobândă este %s%% (%s)" % (num(top["rateMin"], lang), product(top, lang))) if top else "")
        guide_h, intro = "%s față de alte bănci" % bank, "Pozițiile de mai jos compară cea mai mică dobândă „de la” a fiecărei bănci, în %s." % my
        tail = "Date preluate de pe site-ul oficial %s la %s. Rata aprobată depinde de profilul tău; confirm-o la bancă." % (src, e(long_date(asof, lang)))
        faq = faq_cat + [("Ce credite oferă %s?" % bank, "%s: %s." % (count(no, offers_word, lang).capitalize(), products))]
    elif lang == "ru":
        title = "Кредиты %s: ставки от %s%%, сравнение | rata.md" % (bank, num(top["rateMin"], lang)) if top else "Кредиты %s | rata.md" % bank
        desc = "Все %s %s: ставки, ГПС, суммы и сроки в сравнении с остальными %d банками Молдовы. Данные на %s." % (
            count(no, offers_word, lang), bank, others, long_date(asof, lang))
        h1 = ("Кредиты %s:" % bank, "%s в сравнении с другими %d банками." % (count(no, offers_word, lang).capitalize(), others))
        lead = "У %s на rata.md %s%s." % (aka, count(no, offers_word, lang), ("; самая низкая ставка %s%% (%s)" % (num(top["rateMin"], lang), product(top, lang))) if top else "")
        guide_h, intro = "%s в сравнении с другими банками" % bank, "Места ниже сравнивают минимальную ставку «от» каждого банка, %s." % month_year(asof, lang)
        tail = "Данные взяты с официального сайта %s %s. Одобренная ставка зависит от вашего профиля, уточняйте в банке." % (src, e(long_date(asof, lang)))
        faq = faq_cat + [("Какие кредиты есть в %s?" % bank, "%s: %s." % (count(no, offers_word, lang).capitalize(), products))]
    else:
        title = "%s loans: rates from %s%%, compared | rata.md" % (bank, num(top["rateMin"], lang)) if top else "%s loans | rata.md" % bank
        desc = "All %s from %s: rates, APR, amounts and terms, compared with the other %d banks in Moldova. Data as of %s." % (
            count(no, offers_word, lang), bank, others, long_date(asof, lang))
        h1 = ("%s loans:" % bank, "%s compared with %d other banks." % (count(no, offers_word, lang).capitalize(), others))
        lead = "%s has %s on rata.md%s." % (aka, count(no, offers_word, lang), ("; its lowest rate is %s%% (%s)" % (num(top["rateMin"], lang), product(top, lang))) if top else "")
        guide_h, intro = "%s compared with other banks" % bank, "The positions below compare each bank's lowest “from” rate, %s." % my
        tail = "Data taken from the official website %s on %s. The rate you get depends on your profile; confirm it with the bank." % (src, e(long_date(asof, lang)))
        faq = faq_cat + [("What loans does %s offer?" % bank, "%s: %s." % (count(no, offers_word, lang).capitalize(), products))]

    guide = "<h2>%s</h2>\n<p>%s</p>\n<ul>%s</ul>\n<p>%s</p>" % (e(guide_h), e(intro), "".join("<li>%s</li>" % e(x) for x in lines), tail)
    st = [(no, UI[lang]["statOffers"])]
    if top:
        st.append((num(top["rateMin"], lang) + "%", UI[lang]["statRate"]))
    if apr0:
        st.append((num(apr0["aprMin"], lang) + "%", UI[lang]["statApr"]))
    return {"title": title, "desc": desc, "h1": h1, "lead": lead, "guide": guide, "faq": faq,
            "crumb": UI[lang]["loansOf"].format(b=bank), "stats": st, "preset": {"bank": bank}}


def build(key, lang, offers, asof):
    if key in CATS:
        c = category_page(key, lang, offers, asof)
    elif key == "calc":
        c = calc_page(lang, offers, asof)
    else:
        c = bank_page(bank_by_slug(key[5:]), lang, offers, asof)
    c["key"] = key
    c["alt"] = {l: path(key, l) for l in LANGS}
    return c


def links_block(lang, offers, current=None):
    """Internal links to every landing page, shown on all pages."""
    def li(key, text):
        cur = ' aria-current="page"' if key == current else ""
        return '<li><a href="%s"%s>%s</a></li>' % (e(path(key, lang)), cur, e(text))
    banks = sorted({o["bank"] for o in offers}, key=str.lower)
    loans = [li("home", UI[lang]["all"])] + [li(k, LINK_LABEL[k][lang]) for k in CATS + ["calc"]]
    bank_items = [li("bank:" + BANK_SLUG[b], UI[lang]["loansOf"].format(b=b)) for b in banks]
    half = (len(bank_items) + 1) // 2
    return ('<section class="block" id="more"><div class="container"><h2>%s</h2><div class="seo-links">'
            '<div><h3>%s</h3><ul>%s</ul></div><div><h3>%s</h3><ul>%s</ul></div><div><h3 aria-hidden="true">&nbsp;</h3><ul>%s</ul></div>'
            '</div></div></section>') % (e(UI[lang]["more"]), e(UI[lang]["loans"]), "".join(loans),
                                         e(UI[lang]["banks"]), "".join(bank_items[:half]), "".join(bank_items[half:]))
