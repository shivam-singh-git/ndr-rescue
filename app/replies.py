"""Every text the agent can send. Code decides, these fixed templates speak."""

import datetime

LANGUAGES = ("en", "hinglish", "hi", "ta")

TEMPLATES = {
    "open_customer_not_reachable": {
        "en": "Hi {name}, this is Dellivery for {brand}. We could not reach you to deliver your {item}. Which day and slot (morning, afternoon or evening) should we come again?",
        "hinglish": "Namaste {name}, {brand} ki taraf se Dellivery. Aapka {item} dene aaye the par aapse baat nahi ho payi. Dobara kis din aur kis time (subah, dopahar ya shaam) aayein?",
        "hi": "नमस्ते {name}, {brand} की ओर से Dellivery। आपका {item} देने आए थे, पर आपसे संपर्क नहीं हो पाया। दोबारा किस दिन और किस समय (सुबह, दोपहर या शाम) आएँ?",
        "ta": "வணக்கம் {name}, {brand} சார்பாக Dellivery. உங்கள் {item} கொடுக்க வந்தோம், ஆனால் உங்களைத் தொடர்பு கொள்ள முடியவில்லை. மீண்டும் எந்த நாள், எந்த நேரம் (காலை, மதியம், மாலை) வரலாம்?",
    },
    "open_address_issue": {
        "en": "Hi {name}, this is Dellivery for {brand}. We could not find your address to deliver your {item}. Can you send the house or flat number, a landmark and the pincode?",
        "hinglish": "Namaste {name}, {brand} ki taraf se Dellivery. Aapka {item} dene ke liye address nahi mila. Kya aap ghar ya flat number, landmark aur pincode bhej sakte hain?",
        "hi": "नमस्ते {name}, {brand} की ओर से Dellivery। आपका {item} देने के लिए पता नहीं मिल पाया। क्या आप घर या फ़्लैट नंबर, पास का लैंडमार्क और पिनकोड भेज सकते हैं?",
        "ta": "வணக்கம் {name}, {brand} சார்பாக Dellivery. உங்கள் {item} கொடுக்க முகவரியைக் கண்டுபிடிக்க முடியவில்லை. வீட்டு எண், அருகிலுள்ள அடையாளம், பின்கோடு அனுப்ப முடியுமா?",
    },
    "open_future_delivery": {
        "en": "Hi {name}, this is Dellivery for {brand}. Your {item} was not delivered because a later date was asked for. Which day and slot (morning, afternoon or evening) suits you?",
        "hinglish": "Namaste {name}, {brand} ki taraf se Dellivery. Aapne {item} baad ki tareekh par mangwane ko kaha tha, isliye delivery nahi hui. Kis din aur kis time (subah, dopahar ya shaam) aayein?",
        "hi": "नमस्ते {name}, {brand} की ओर से Dellivery। आपने बाद की तारीख माँगी थी, इसलिए {item} की डिलीवरी नहीं हुई। किस दिन और किस समय (सुबह, दोपहर या शाम) आएँ?",
        "ta": "வணக்கம் {name}, {brand} சார்பாக Dellivery. நீங்கள் பிந்தைய தேதியில் வழங்கக் கேட்டதால் {item} இன்னும் வழங்கப்படவில்லை. எந்த நாள், எந்த நேரம் (காலை, மதியம், மாலை) உங்களுக்கு வசதி?",
    },
    "open_customer_refused": {
        "en": "Hi {name}, this is Dellivery for {brand}. Your {item} was returned to us at the door. On which day and slot (morning, afternoon or evening) should we deliver again, or should we cancel the order?",
        "hinglish": "Namaste {name}, {brand} ki taraf se Dellivery. Aapka {item} darwaze se wapas aa gaya. Dobara kis din aur kis time (subah, dopahar ya shaam) aayein, ya order cancel kar dein?",
        "hi": "नमस्ते {name}, {brand} की ओर से Dellivery। आपका {item} दरवाज़े से वापस आ गया। दोबारा किस दिन और किस समय (सुबह, दोपहर या शाम) आएँ, या ऑर्डर रद्द कर दें?",
        "ta": "வணக்கம் {name}, {brand} சார்பாக Dellivery. உங்கள் {item} வாசலில் இருந்து திரும்பி வந்தது. மீண்டும் எந்த நாள், எந்த நேரம் (காலை, மதியம், மாலை) வரலாம், அல்லது ஆர்டரை ரத்து செய்யவா?",
    },
    "open_cod_not_ready": {
        "en": "Hi {name}, this is Dellivery for {brand}. Your {item} was not delivered as the cash of Rs {amount} was not ready. Would you like to pay online, or choose another day?",
        "hinglish": "Namaste {name}, {brand} ki taraf se Dellivery. Rs {amount} cash ready nahi tha, isliye {item} deliver nahi hua. Online pay karenge ya koi aur din chunenge?",
        "hi": "नमस्ते {name}, {brand} की ओर से Dellivery। ₹{amount} नकद तैयार न होने से {item} की डिलीवरी नहीं हुई। क्या आप ऑनलाइन भुगतान करेंगे या कोई और दिन चुनेंगे?",
        "ta": "வணக்கம் {name}, {brand} சார்பாக Dellivery. ₹{amount} பணம் தயாராக இல்லாததால் {item} வழங்கப்படவில்லை. ஆன்லைனில் செலுத்துகிறீர்களா, அல்லது வேறு நாள் வேண்டுமா?",
    },
    "open_cod_not_ready_no_amount": {
        "en": "Hi {name}, this is Dellivery for {brand}. Your {item} was not delivered as the cash was not ready. Would you like to pay online, or choose another day?",
        "hinglish": "Namaste {name}, {brand} ki taraf se Dellivery. Cash ready nahi tha, isliye {item} deliver nahi hua. Online pay karenge ya koi aur din chunenge?",
        "hi": "नमस्ते {name}, {brand} की ओर से Dellivery। नकद तैयार न होने से {item} की डिलीवरी नहीं हुई। क्या आप ऑनलाइन भुगतान करेंगे या कोई और दिन चुनेंगे?",
        "ta": "வணக்கம் {name}, {brand} சார்பாக Dellivery. பணம் தயாராக இல்லாததால் {item} வழங்கப்படவில்லை. ஆன்லைனில் செலுத்துகிறீர்களா, அல்லது வேறு நாள் வேண்டுமா?",
    },
    "confirm_prepaid_no_amount": {
        "en": "We will change your order to online payment and send you a payment link. Shall we? Please reply YES or NO.",
        "hinglish": "Aapke order ko online payment mein badal kar payment link bhejenge. Theek hai? HAAN ya NAHI likhein.",
        "hi": "आपके ऑर्डर को ऑनलाइन भुगतान में बदलकर भुगतान लिंक भेजेंगे। ठीक है? कृपया हाँ या नहीं लिखें।",
        "ta": "உங்கள் ஆர்டரை ஆன்லைன் கட்டணமாக மாற்றி, கட்டண இணைப்பை அனுப்புவோம். சரியா? ஆம் அல்லது இல்லை என்று பதிலளிக்கவும்.",
    },
    "open_other": {
        "en": "Hi {name}, this is Dellivery for {brand}. We could not deliver your {item}. Which day and slot (morning, afternoon or evening) should we come again?",
        "hinglish": "Namaste {name}, {brand} ki taraf se Dellivery. Aapka {item} deliver nahi ho paya. Dobara kis din aur kis time (subah, dopahar ya shaam) aayein?",
        "hi": "नमस्ते {name}, {brand} की ओर से Dellivery। आपका {item} डिलीवर नहीं हो पाया। दोबारा किस दिन और किस समय (सुबह, दोपहर या शाम) आएँ?",
        "ta": "வணக்கம் {name}, {brand} சார்பாக Dellivery. உங்கள் {item} வழங்க முடியவில்லை. மீண்டும் எந்த நாள், எந்த நேரம் (காலை, மதியம், மாலை) வரலாம்?",
    },
    "confirm_reattempt": {
        "en": "We will deliver on {day} in the {slot}. Is that right? Please reply YES or NO.",
        "hinglish": "Hum {day} ko {slot} ke time delivery karenge. Sahi hai? HAAN ya NAHI likhein.",
        "hi": "हम {day} को {slot} के समय डिलीवरी करेंगे। क्या यह सही है? कृपया हाँ या नहीं लिखें।",
        "ta": "{day} அன்று {slot} நேரத்தில் வழங்குவோம். இது சரியா? ஆம் அல்லது இல்லை என்று பதிலளிக்கவும்.",
    },
    "confirm_address": {
        "en": "Your new address: {line1}, landmark {landmark}, pincode {pincode}. Is that right? Please reply YES or NO.",
        "hinglish": "Aapka naya address: {line1}, landmark {landmark}, pincode {pincode}. Sahi hai? HAAN ya NAHI likhein.",
        "hi": "आपका नया पता यह दर्ज करना है: {line1}, पहचान की जगह {landmark}, पिनकोड {pincode}। क्या यह पूरा पता सही है? कृपया हाँ या नहीं लिखकर बताइए।",
        "ta": "உங்கள் புதிய முகவரியாக இதைப் பதிவு செய்யப் போகிறோம்: {line1}, அருகிலுள்ள அடையாளம் {landmark}, பின்கோடு {pincode}. இந்த முழு முகவரி சரியா? ஆம் அல்லது இல்லை என்று பதிலளிக்கவும்.",
    },
    "confirm_prepaid": {
        "en": "We will change your order to online payment of Rs {amount} and send you a payment link. Shall we? Please reply YES or NO.",
        "hinglish": "Aapke order ko Rs {amount} ke online payment mein badal kar payment link bhejenge. Theek hai? HAAN ya NAHI likhein.",
        "hi": "आपके ऑर्डर को ₹{amount} के ऑनलाइन भुगतान में बदलकर भुगतान लिंक भेजेंगे। ठीक है? कृपया हाँ या नहीं लिखें।",
        "ta": "உங்கள் ஆர்டரை ₹{amount} ஆன்லைன் கட்டணமாக மாற்றி, கட்டண இணைப்பை அனுப்புவோம். சரியா? ஆம் அல்லது இல்லை என்று பதிலளிக்கவும்.",
    },
    "confirm_rto": {
        "en": "We will cancel this delivery and return the order to the seller. Shall we? Please reply YES or NO.",
        "hinglish": "Hum yeh delivery cancel karke order seller ko wapas bhej denge. Theek hai? HAAN ya NAHI likhein.",
        "hi": "हम यह डिलीवरी रद्द करके ऑर्डर विक्रेता को वापस भेज देंगे। ठीक है? कृपया हाँ या नहीं लिखें।",
        "ta": "இந்த டெலிவரியை ரத்து செய்து, ஆர்டரை விற்பனையாளருக்குத் திருப்பி அனுப்புவோம். சரியா? ஆம் அல்லது இல்லை என்று பதிலளிக்கவும்.",
    },
    "done_reattempt": {
        "en": "Done. We will come on {day} in the {slot}. Thank you!",
        "hinglish": "Ho gaya. Hum {day} ko {slot} ke time aayenge. Dhanyavaad!",
        "hi": "हो गया। हम {day} को {slot} के समय आएँगे। धन्यवाद!",
        "ta": "பதிவு செய்யப்பட்டது. {day} அன்று {slot} நேரத்தில் வருவோம். நன்றி!",
    },
    "done_address": {
        "en": "Done. Your address is updated. Thank you!",
        "hinglish": "Ho gaya. Aapka address update ho gaya hai. Dhanyavaad!",
        "hi": "हो गया। आपका पता बदल दिया गया है। धन्यवाद!",
        "ta": "உங்கள் முகவரி மாற்றப்பட்டது. நன்றி!",
    },
    "done_prepaid": {
        "en": "Done. We have sent you the payment link. Thank you!",
        "hinglish": "Ho gaya. Payment link aapko bhej diya gaya hai. Dhanyavaad!",
        "hi": "हो गया। भुगतान लिंक आपको भेज दिया गया है। धन्यवाद!",
        "ta": "கட்டண இணைப்பு உங்களுக்கு அனுப்பப்பட்டது. நன்றி!",
    },
    "done_rto": {
        "en": "Done. The order will go back to the seller. Thank you for telling us.",
        "hinglish": "Ho gaya. Order seller ko wapas chala jayega. Batane ke liye dhanyavaad.",
        "hi": "हो गया। ऑर्डर विक्रेता को वापस भेज दिया जाएगा। बताने के लिए धन्यवाद।",
        "ta": "ஆர்டர் விற்பனையாளருக்குத் திருப்பி அனுப்பப்படும். தெரிவித்ததற்கு நன்றி.",
    },
    "ask_day_and_slot": {
        "en": "Which day and slot (morning, afternoon or evening) should we come?",
        "hinglish": "Kis din aur kis time (subah, dopahar ya shaam) aayein?",
        "hi": "किस दिन और किस समय (सुबह, दोपहर या शाम) आएँ?",
        "ta": "எந்த நாள், எந்த நேரம் (காலை, மதியம், மாலை) வரலாம்?",
    },
    "ask_day": {
        "en": "Which day should we come: today, tomorrow or day after tomorrow?",
        "hinglish": "Kis din aayein: aaj, kal ya parso?",
        "hi": "किस दिन आएँ: आज, कल या परसों?",
        "ta": "எந்த நாள் வரலாம்: இன்று, நாளை அல்லது நாளை மறுநாள்?",
    },
    "ask_slot": {
        "en": "What time suits you: morning, afternoon or evening?",
        "hinglish": "Kis time aayein: subah, dopahar ya shaam?",
        "hi": "किस समय आएँ: सुबह, दोपहर या शाम?",
        "ta": "எந்த நேரம் வசதி: காலை, மதியம் அல்லது மாலை?",
    },
    "ask_address": {
        "en": "Please send the house or flat number, street, landmark and pincode in one message.",
        "hinglish": "Ghar ya flat number, gali, landmark aur pincode ek hi message mein bhejein.",
        "hi": "कृपया घर या फ़्लैट नंबर, गली, पास का लैंडमार्क और पिनकोड एक ही संदेश में भेजें।",
        "ta": "வீட்டு எண், தெரு, அருகிலுள்ள அடையாளம், பின்கோடு ஆகியவற்றை ஒரே செய்தியில் அனுப்பவும்.",
    },
    "ask_landmark": {
        "en": "Please send a nearby landmark, like: near City Mall",
        "hinglish": "Paas ka koi landmark bhejein, jaise: City Mall ke paas",
        "hi": "पास का कोई लैंडमार्क भेजें, जैसे: City Mall के पास",
        "ta": "அருகிலுள்ள ஒரு அடையாளத்தை அனுப்பவும். உதாரணம்: City Mall அருகில்",
    },
    "ask_pincode": {
        "en": "Please send your 6-digit pincode.",
        "hinglish": "Apna 6 digit ka pincode bhejein.",
        "hi": "कृपया अपना 6 अंकों का पिनकोड भेजें।",
        "ta": "உங்கள் 6 இலக்க பின்கோடு எண்ணை அனுப்பவும்.",
    },
    "date_alternative": {
        "en": "That time is not possible. The nearest day we can deliver is {day}, in the {slot}. Is that fine? Please reply YES or NO.",
        "hinglish": "Us time par delivery nahi ho sakti. Sabse nazdeeki din jab hum delivery kar sakte hain: {day}, {slot} ke time. Theek hai? HAAN ya NAHI likhein.",
        "hi": "उस समय डिलीवरी नहीं हो सकती। सबसे नज़दीकी दिन जब हम डिलीवरी कर सकते हैं: {day}, {slot} के समय। ठीक है? कृपया हाँ या नहीं लिखें।",
        "ta": "அந்த நேரத்தில் வழங்க முடியாது. நாங்கள் வழங்கக்கூடிய மிக அருகிலுள்ள நாள் {day}, {slot} நேரம். சரியா? ஆம் அல்லது இல்லை என்று பதிலளிக்கவும்.",
    },
    "pincode_invalid": {
        "en": "{pincode} is not a 6-digit pincode. Please send the correct one.",
        "hinglish": "{pincode} 6 digit ka pincode nahi hai. Sahi pincode bhejein.",
        "hi": "{pincode} 6 अंकों का पिनकोड नहीं है। कृपया सही पिनकोड भेजें।",
        "ta": "{pincode} என்பது 6 இலக்க பின்கோடு அல்ல. சரியான பின்கோடு எண்ணை அனுப்பவும்.",
    },
    "pincode_not_serviceable": {
        "en": "Sorry, we do not deliver to pincode {pincode}. Please send another pincode.",
        "hinglish": "Maaf kijiye, pincode {pincode} par hum delivery nahi karte. Koi aur pincode bhejein.",
        "hi": "माफ़ कीजिए, पिनकोड {pincode} पर हम डिलीवरी नहीं करते। कोई और पिनकोड भेजें।",
        "ta": "மன்னிக்கவும், {pincode} பின்கோடு எண்ணுக்கு நாங்கள் வழங்குவதில்லை. வேறு பின்கோடு எண்ணை அனுப்பவும்.",
    },
    "ask_again": {
        "en": "No problem. Please tell us what you would like instead.",
        "hinglish": "Koi baat nahi. Batayein aap kya chahte hain.",
        "hi": "कोई बात नहीं। बताइए आप क्या चाहते हैं।",
        "ta": "பரவாயில்லை. உங்களுக்கு என்ன வேண்டும் என்று சொல்லுங்கள்.",
    },
    "write_failed": {
        "en": "Sorry, we could not save this right now. Our team will confirm it with you.",
        "hinglish": "Maaf kijiye, abhi yeh save nahi ho paya. Hamari team aapse confirm karegi.",
        "hi": "माफ़ कीजिए, अभी यह सेव नहीं हो पाया। हमारी टीम आपसे पुष्टि करेगी।",
        "ta": "மன்னிக்கவும், இப்போது இதைப் பதிவு செய்ய முடியவில்லை. எங்கள் குழு உங்களிடம் உறுதி செய்யும்.",
    },
    "no_promise": {
        "en": "Sorry, we cannot change the price or the payment terms. We can deliver again, or cancel and return the order. What would you like?",
        "hinglish": "Maaf kijiye, hum price ya payment ki sharten nahi badal sakte. Dobara delivery kar sakte hain, ya order cancel karke wapas bhej sakte hain. Aap kya chahenge?",
        "hi": "माफ़ कीजिए, हम कीमत या भुगतान की शर्तें नहीं बदल सकते। हम दोबारा डिलीवरी कर सकते हैं, या ऑर्डर रद्द करके वापस भेज सकते हैं। आप क्या चाहेंगे?",
        "ta": "மன்னிக்கவும், விலையையோ கட்டண விதிமுறைகளையோ மாற்ற முடியாது. மீண்டும் வழங்கலாம், அல்லது ஆர்டரை ரத்து செய்து திருப்பி அனுப்பலாம். என்ன செய்யலாம்?",
    },
    "redirect": {
        "en": "I can only help with this delivery. You can choose a new day, fix the address, pay online or cancel the order.",
        "hinglish": "Main sirf is delivery mein madad kar sakta hoon. Naya din chunein, address theek karein, online pay karein ya order cancel karein.",
        "hi": "मैं केवल इस डिलीवरी में मदद कर सकता हूँ। आप नया दिन चुन सकते हैं, पता ठीक कर सकते हैं, ऑनलाइन भुगतान कर सकते हैं या ऑर्डर रद्द कर सकते हैं।",
        "ta": "இந்த டெலிவரிக்கு மட்டுமே உதவ முடியும். புதிய நாளைத் தேர்வு செய்யலாம், முகவரியைத் திருத்தலாம், ஆன்லைனில் செலுத்தலாம் அல்லது ஆர்டரை ரத்து செய்யலாம்.",
    },
    "closing_abuse": {
        "en": "Sorry for the trouble. You will get no more messages from us. To reach our team, write to {ops_contact}.",
        "hinglish": "Pareshani ke liye maaf kijiye. Ab hamari taraf se koi message nahi aayega. Hamari team se baat karne ke liye likhein: {ops_contact}",
        "hi": "परेशानी के लिए माफ़ कीजिए। अब हमारी ओर से कोई संदेश नहीं आएगा। हमारी टीम से संपर्क करने के लिए लिखें: {ops_contact}",
        "ta": "சிரமத்திற்கு மன்னிக்கவும். இனி எங்களிடமிருந்து செய்திகள் வராது. எங்கள் குழுவைத் தொடர்பு கொள்ள எழுதவும்: {ops_contact}",
    },
    "opt_out_confirm": {
        "en": "Okay. You will get no more messages about this order.",
        "hinglish": "Theek hai. Is order ke baare mein ab koi message nahi aayega.",
        "hi": "ठीक है। इस ऑर्डर के बारे में अब कोई संदेश नहीं आएगा।",
        "ta": "சரி. இந்த ஆர்டர் பற்றி இனி எந்தச் செய்தியும் வராது.",
    },
    "stop_hint": {
        "en": "If you want no more messages from us about this order, reply STOP. Otherwise tell us a day and a time for the delivery.",
        "hinglish": "Agar is order ke baare mein aur message nahi chahiye, to STOP likhein. Nahi to delivery ke liye din aur time batayein.",
        "hi": "अगर इस ऑर्डर के बारे में और संदेश नहीं चाहिए, तो STOP लिखें। नहीं तो डिलीवरी के लिए दिन और समय बताएँ।",
        "ta": "இந்த ஆர்டர் பற்றி இனி எங்கள் செய்திகள் வேண்டாம் என்றால், STOP என்று பதிலளிக்கவும். இல்லையெனில், டெலிவரிக்கு ஒரு நாளும் நேரமும் சொல்லுங்கள்.",
    },
    "reminder": {
        "en": "Hi {name}, just a reminder about your {brand} delivery. Please reply so that we can help.",
        "hinglish": "Namaste {name}, aapki {brand} delivery ke liye ek reminder. Jawab dein taaki hum madad kar sakein.",
        "hi": "नमस्ते {name}, आपकी {brand} डिलीवरी के बारे में एक याद दिलाना। कृपया जवाब दें ताकि हम मदद कर सकें।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} டெலிவரி பற்றிய ஒரு நினைவூட்டல். நாங்கள் உதவ, தயவுசெய்து பதிலளிக்கவும்.",
    },
    "handoff": {
        "en": "Our support team will take this from here.",
        "hinglish": "Ab hamari support team aapki madad karegi.",
        "hi": "अब हमारी सहायता टीम आपकी मदद करेगी।",
        "ta": "இனி எங்கள் உதவிக் குழு உங்களுக்கு உதவும்.",
    },
}
MESSAGE_KEYS = tuple(TEMPLATES)

WEEKDAY_NAMES = {
    "en": ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
    "hinglish": ("Somvaar", "Mangalvaar", "Budhvaar", "Guruvaar", "Shukravaar", "Shanivaar", "Ravivaar"),
    "hi": ("सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"),
    "ta": ("திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"),
}
MONTH_NAMES = {
    "en": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
    "hinglish": ("Jan", "Feb", "March", "April", "May", "June", "July", "Aug", "Sep", "Oct", "Nov", "Dec"),
    "hi": ("जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"),
    "ta": ("ஜனவரி", "பிப்ரவரி", "மார்ச்", "ஏப்ரல்", "மே", "ஜூன்", "ஜூலை", "ஆகஸ்ட்", "செப்டம்பர்", "அக்டோபர்", "நவம்பர்", "டிசம்பர்"),
}
SLOT_NAMES = {
    "en": {"morning": "morning", "afternoon": "afternoon", "evening": "evening"},
    "hinglish": {"morning": "subah", "afternoon": "dopahar", "evening": "shaam"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम"},
    "ta": {"morning": "காலை", "afternoon": "மதியம்", "evening": "மாலை"},
}


CITY_LANGUAGES = {
    "Chennai": "ta", "Coimbatore": "ta", "Delhi": "hi", "Jaipur": "hi", "Lucknow": "hi", "Mumbai": "hi", "Patna": "hi",
}


def language_for(preferred, city):
    """Use the preferred language of the customer, else the usual one of the city."""
    if preferred in LANGUAGES:
        return preferred
    return CITY_LANGUAGES.get(city, "en")


OPENER_REASONS = ("CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "FUTURE_DELIVERY", "CUSTOMER_REFUSED", "COD_NOT_READY")


def opener_key(reason_code):
    """Return the opener for an NDR reason, with a general one for a reason we do not know."""
    if reason_code == "FUTURE_DELIVERY_REQUESTED":  # The code that the TMS sends.
        return "open_future_delivery"
    if reason_code in OPENER_REASONS:
        return "open_" + reason_code.lower()
    return "open_other"


def reattempt_question(draft):
    """Return the question for what a re-attempt still lacks, or None when it is complete."""
    if "date" in draft and "slot" in draft:
        return None
    if "date" in draft:
        return "ask_slot"
    if "slot" in draft:
        return "ask_day"
    return "ask_day_and_slot"


def address_question(draft):
    """Return the question for the first missing address part, or None when it is complete."""
    for part, question in (("pincode", "ask_pincode"), ("line1", "ask_address"), ("landmark", "ask_landmark")):
        if part not in draft:
            return question
    return None


def asked_part(draft):
    """Return the one address part our next question asks for, or None when it asks for several."""
    missing = [part for part in ("pincode", "line1", "landmark") if part not in draft]
    # The line1 question asks for the whole address, unless nothing else is missing.
    if not missing or (missing[0] == "line1" and len(missing) > 1):
        return None
    return missing[0]


AMOUNT_KEYS = ("open_cod_not_ready", "confirm_prepaid")


def _known(language):
    """Return the language when we have it, else English."""
    if language in LANGUAGES:
        return language
    return "en"


def render(key, language, **values):
    """Fill one template. A missing value raises KeyError, so that no half message is ever sent."""
    # The TMS may have no amount, and the customer must never read "None".
    if key in AMOUNT_KEYS and "amount" in values and values["amount"] is None:
        key = key + "_no_amount"
    template = TEMPLATES[key][_known(language)]
    # An NDR may have no name, and "Hi , this is" must never be sent.
    if "name" in values and not values["name"]:
        template = template.replace(" {name}", "")
    return template.format(**values)


def day_text(day, language):
    """Return a date the way the customer reads it, with weekday and month in their language."""
    language = _known(language)
    return "%s %d %s" % (WEEKDAY_NAMES[language][day.weekday()], day.day, MONTH_NAMES[language][day.month - 1])


def booking_values(day, slot, language):
    """Return the day and slot of a booking as the values that the templates take."""
    return {"day": day_text(day, language), "slot": slot_text(slot, language)}


def done_values(action, language):
    """Return the values of the done message, which only a re-attempt has."""
    if action["kind"] != "reattempt":
        return {}
    return booking_values(datetime.date.fromisoformat(action["date"]), action["slot"], language)


def slot_text(slot, language):
    """Return the name of a slot in the language of the customer."""
    return SLOT_NAMES[_known(language)][slot]
