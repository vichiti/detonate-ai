"""What to do after sharing an OTP, paying, or installing an app a scammer asked for.

Same steps and wording as the web app (frontend/src/rescue.js and i18n). The phone number and
web addresses are fixed official ones: nothing from a checked message is ever offered as a
number to call.
"""

QUESTION = {
    "en": "Did you already share an OTP, send money, or install an app?",
    "hi": "क्या आपने पहले ही OTP बताया, पैसे भेजे या कोई ऐप इंस्टॉल किया?",
}

NOT_YET = {
    "en": "Good. Don’t open the link, pay or reply. Delete the message and block the sender.",
    "hi": "अच्छा है। लिंक न खोलें, भुगतान न करें, जवाब न दें। मैसेज डिलीट करें और भेजने वाले को ब्लॉक करें।",
}

ACT_NOW = {
    "en": "Don’t panic. Act now, in this order.",
    "hi": "घबराएँ नहीं। अभी इसी क्रम में करें।",
}

STEPS = [
    {"id": "call_1930", "phone": "1930",
     "en": ("Call 1930 now", "National Cyber Crime Helpline. Calling in the first hours gives the best chance to stop the money."),
     "hi": ("अभी 1930 पर कॉल करें", "राष्ट्रीय साइबर अपराध हेल्पलाइन। पहले कुछ घंटों में कॉल करने से पैसा रुकने की सबसे ज़्यादा संभावना है।")},
    {"id": "report_online", "url": "https://cybercrime.gov.in",
     "en": ("Report it on cybercrime.gov.in", "Choose “Report financial fraud”. Write down the complaint number."),
     "hi": ("cybercrime.gov.in पर शिकायत करें", "“वित्तीय धोखाधड़ी की शिकायत” चुनें। शिकायत नंबर लिख लें।")},
    {"id": "block_bank",
     "en": ("Call your bank to block card, UPI and net banking", "Use only the number on the back of your card or in your bank’s official app. Never a number from the message or a search ad."),
     "hi": ("बैंक को कॉल करके कार्ड, UPI और नेट बैंकिंग बंद करवाएँ", "सिर्फ़ अपने कार्ड के पीछे लिखा या बैंक के आधिकारिक ऐप वाला नंबर इस्तेमाल करें। मैसेज या सर्च विज्ञापन वाला नंबर कभी नहीं।")},
    {"id": "change_pins",
     "en": ("Change your UPI PIN and passwords", "UPI PIN in your UPI app. Then email, net banking and any password you typed on that page."),
     "hi": ("UPI PIN और पासवर्ड बदलें", "UPI PIN अपने UPI ऐप में बदलें। फिर ईमेल, नेट बैंकिंग और उस पेज पर डाला हर पासवर्ड।")},
    {"id": "remove_apps",
     "en": ("Uninstall screen-sharing or remote-control apps", "Any app a caller asked you to install (screen share, “support” apps). Then restart your phone."),
     "hi": ("स्क्रीन-शेयरिंग या रिमोट-कंट्रोल ऐप हटाएँ", "कोई भी ऐप जो कॉल करने वाले ने इंस्टॉल करवाया (स्क्रीन शेयर, “सपोर्ट” ऐप)। फिर फ़ोन रीस्टार्ट करें।")},
    {"id": "report_number", "url": "https://sancharsaathi.gov.in",
     "en": ("Report the number on Sanchar Saathi (Chakshu)", "Report the SMS or caller’s number as fraud."),
     "hi": ("संचार साथी (चक्षु) पर नंबर की शिकायत करें", "SMS या कॉल करने वाले का नंबर धोखाधड़ी के रूप में दर्ज करें।")},
    {"id": "save_proof",
     "en": ("Save screenshots and transaction IDs", "The message, the sender’s number, UPI / transaction IDs and bank SMS. Police and the bank will ask for them."),
     "hi": ("स्क्रीनशॉट और ट्रांज़ैक्शन ID संभालकर रखें", "मैसेज, भेजने वाले का नंबर, UPI / ट्रांज़ैक्शन ID और बैंक के SMS। पुलिस और बैंक इन्हें माँगेंगे।")},
]


def rescue_plan(already_acted, language="en"):
    """The steps to take (already_acted True or unknown), or the 'not yet' advice (False)."""
    if already_acted is False:
        return {"already_acted": False, "advice": NOT_YET[language], "steps": []}
    steps = []
    for number, step in enumerate(STEPS, start=1):
        title, how = step[language]
        item = {"number": number, "id": step["id"], "title": title, "how": how}
        for key in ("phone", "url"):
            if key in step:
                item[key] = step[key]
        steps.append(item)
    return {"already_acted": already_acted, "advice": ACT_NOW[language], "steps": steps}
