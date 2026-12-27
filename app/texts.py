"""Every sentence our chat agent can say, in four languages. No AI writes text for customers.

A name in curly brackets is a fact, for example {brand}. `say` in replies.py puts it in.

Rules for every text, checked by the tests: no word about money off or money back, no links and no
clock times. Only done, returned, already and stopped may say that something is finished.
"""

from app.form import Language, Tone

TEXTS: dict[str, dict[Language, str]] = {
    # The first message to a customer. Each one begins with hello, and stop_hint is added under it.
    "hello": {
        "en": "Hello from Dellivery!",
        "hi": "Dellivery की ओर से नमस्ते!",
        "hinglish": "Dellivery ki taraf se namaste!",
        "ta": "Dellivery-யிலிருந்து வணக்கம்!",
    },
    "open_day_missed": {
        "en": "Hello from Dellivery! We tried to deliver your {brand} parcel but could not reach you. Which day and time should we come again, for example tomorrow evening?",
        "hi": "Dellivery की ओर से नमस्ते! हमने आपका {brand} पार्सल पहुँचाने की कोशिश की, लेकिन आपसे संपर्क नहीं हो पाया। हम दोबारा किस दिन और किस समय आएँ, जैसे कल शाम?",
        "hinglish": "Dellivery ki taraf se namaste! Humne aapka {brand} parcel deliver karne ki koshish ki, lekin aapse contact nahi ho paaya. Hum dobara kis din aur kis time aayein, jaise kal shaam?",
        "ta": "Dellivery-யிலிருந்து வணக்கம்! உங்கள் {brand} பார்சலை டெலிவரி செய்ய முயன்றோம், ஆனால் உங்களைத் தொடர்புகொள்ள முடியவில்லை. மீண்டும் எந்த நாளில், எந்த நேரத்தில் வரலாம், உதாரணமாக நாளை மாலை?",
    },
    "open_day_later": {
        "en": "Hello from Dellivery! You asked for a later delivery of your {brand} parcel. Which day and time would suit you?",
        "hi": "Dellivery की ओर से नमस्ते! आपने अपने {brand} पार्सल की डिलीवरी बाद में करने को कहा था। आपके लिए कौन सा दिन और समय ठीक रहेगा?",
        "hinglish": "Dellivery ki taraf se namaste! Aapne apne {brand} parcel ki delivery baad mein karne ko kaha tha. Aapke liye kaunsa din aur time theek rahega?",
        "ta": "Dellivery-யிலிருந்து வணக்கம்! உங்கள் {brand} பார்சலைப் பிறகு கொண்டு வரச் சொல்லியிருந்தீர்கள். உங்களுக்கு எந்த நாள், எந்த நேரம் வசதியாக இருக்கும்?",
    },
    "open_address": {
        "en": "Hello from Dellivery! We could not find the delivery address of your {brand} parcel. Please send the full address: house number, street, landmark and 6-digit pincode.",
        "hi": "Dellivery की ओर से नमस्ते! हम आपके {brand} पार्सल का पता ढूँढ नहीं पाए। कृपया पूरा पता भेजें: मकान नंबर, गली या सड़क, लैंडमार्क और 6 अंकों का पिनकोड।",
        "hinglish": "Dellivery ki taraf se namaste! Hum aapke {brand} parcel ka address dhoondh nahi paaye. Please poora address bhejiye: house number, street, landmark aur 6-digit pincode.",
        "ta": "Dellivery-யிலிருந்து வணக்கம்! உங்கள் {brand} பார்சலுக்கான முகவரியை எங்களால் கண்டுபிடிக்க முடியவில்லை. தயவுசெய்து முழு முகவரியை அனுப்புங்கள்: வீட்டு எண், தெரு, லேண்ட்மார்க் மற்றும் 6 இலக்க பின்கோடு.",
    },
    "open_address_pincode": {
        "en": "Hello from Dellivery! The pincode on your {brand} parcel does not match the address. Please send the full address with the right pincode.",
        "hi": "Dellivery की ओर से नमस्ते! आपके {brand} पार्सल का पिनकोड पते से मेल नहीं खाता। कृपया सही पिनकोड के साथ पूरा पता भेजें।",
        "hinglish": "Dellivery ki taraf se namaste! Aapke {brand} parcel ka pincode address se match nahi karta. Please sahi pincode ke saath poora address bhejiye.",
        "ta": "Dellivery-யிலிருந்து வணக்கம்! உங்கள் {brand} பார்சலில் உள்ள பின்கோடு முகவரியுடன் பொருந்தவில்லை. தயவுசெய்து சரியான பின்கோடுடன் முழு முகவரியை அனுப்புங்கள்.",
    },
    "open_address_house": {
        "en": "Hello from Dellivery! The house number is missing on your {brand} parcel. Please send the full address.",
        "hi": "Dellivery की ओर से नमस्ते! आपके {brand} पार्सल के पते में मकान नंबर नहीं है। कृपया पूरा पता भेजें।",
        "hinglish": "Dellivery ki taraf se namaste! Aapke {brand} parcel ke address mein house number nahi hai. Please poora address bhejiye.",
        "ta": "Dellivery-யிலிருந்து வணக்கம்! உங்கள் {brand} பார்சலின் முகவரியில் வீட்டு எண் இல்லை. தயவுசெய்து முழு முகவரியை அனுப்புங்கள்.",
    },
    "open_address_landmark": {
        "en": "Hello from Dellivery! Our courier could not find the place for your {brand} parcel. Please send the full address with a landmark near you.",
        "hi": "Dellivery की ओर से नमस्ते! हमारा कूरियर आपके {brand} पार्सल के पते तक नहीं पहुँच पाया। कृपया पास के किसी लैंडमार्क के साथ पूरा पता भेजें।",
        "hinglish": "Dellivery ki taraf se namaste! Humare courier ko aapke {brand} parcel ki location nahi mili. Please paas ke kisi landmark ke saath poora address bhejiye.",
        "ta": "Dellivery-யிலிருந்து வணக்கம்! உங்கள் {brand} பார்சலுக்கான இடத்தை எங்கள் டெலிவரி ஊழியரால் கண்டுபிடிக்க முடியவில்லை. தயவுசெய்து அருகிலுள்ள லேண்ட்மார்க்குடன் முழு முகவரியை அனுப்புங்கள்.",
    },
    "open_refused": {
        "en": "Hello from Dellivery! Your {brand} parcel was not accepted at the door. Do you still want it? YES: we bring it again. NO: we send it back.",
        "hi": "Dellivery की ओर से नमस्ते! डिलीवरी के समय आपका {brand} पार्सल नहीं लिया गया। क्या आपको यह अब भी चाहिए? हाँ: हम दोबारा लाएँगे। नहीं: हम वापस भेज देंगे।",
        "hinglish": "Dellivery ki taraf se namaste! Delivery ke time aapka {brand} parcel nahi liya gaya. Kya aapko yeh ab bhi chahiye? Haan: hum dobara laayenge. Nahi: hum wapas bhej denge.",
        "ta": "Dellivery-யிலிருந்து வணக்கம்! டெலிவரியின்போது உங்கள் {brand} பார்சல் பெற்றுக்கொள்ளப்படவில்லை. அது இன்னும் உங்களுக்கு வேண்டுமா? ஆம்: மீண்டும் கொண்டு வருவோம். இல்லை: திருப்பி அனுப்புவோம்.",
    },
    "open_not_ordered": {
        "en": "Hello from Dellivery! Our courier was told that this {brand} parcel was not ordered. Maybe someone at home ordered it. Do you still want it? YES: we bring it again. NO: we send it back.",
        "hi": "Dellivery की ओर से नमस्ते! हमारे कूरियर को बताया गया कि यह {brand} पार्सल ऑर्डर नहीं किया गया था। हो सकता है, घर में किसी और ने मँगाया हो। क्या आपको यह चाहिए? हाँ: हम दोबारा लाएँगे। नहीं: हम वापस भेज देंगे।",
        "hinglish": "Dellivery ki taraf se namaste! Humare courier ko bataya gaya ki yeh {brand} parcel order nahi kiya gaya tha. Ho sakta hai, ghar mein kisi aur ne mangaya ho. Kya aapko yeh chahiye? Haan: hum dobara laayenge. Nahi: hum wapas bhej denge.",
        "ta": "Dellivery-யிலிருந்து வணக்கம்! இந்த {brand} பார்சலை ஆர்டர் செய்யவில்லை என்று எங்கள் ஊழியரிடம் சொல்லப்பட்டது. வீட்டில் யாராவது ஆர்டர் செய்திருக்கலாம். இது உங்களுக்கு வேண்டுமா? ஆம்: மீண்டும் கொண்டு வருவோம். இல்லை: திருப்பி அனுப்புவோம்.",
    },
    "open_cash": {
        "en": "Hello from Dellivery! The {amount} in cash for your {brand} parcel was not ready. Would you like to pay online instead? YES: pay online. NO: pay cash on a new day.",
        "hi": "Dellivery की ओर से नमस्ते! आपके {brand} पार्सल के लिए {amount} की नकद राशि तैयार नहीं थी। क्या नकद की जगह ऑनलाइन भुगतान ठीक रहेगा? हाँ: ऑनलाइन भुगतान। नहीं: किसी और दिन नकद।",
        "hinglish": "Dellivery ki taraf se namaste! Aapke {brand} parcel ke liye {amount} cash ready nahi tha. Kya cash ki jagah online payment theek rahega? Haan: online payment. Nahi: kisi aur din cash.",
        "ta": "Dellivery-யிலிருந்து வணக்கம்! உங்கள் {brand} பார்சலுக்கான {amount} ரொக்கம் டெலிவரியின்போது தயாராக இல்லை. அதற்குப் பதிலாக ஆன்லைனில் செலுத்த விரும்புகிறீர்களா? ஆம்: ஆன்லைனில் செலுத்தலாம். இல்லை: வேறொரு நாளில் ரொக்கம்.",
    },
    "stop_hint": {
        "en": "Reply STOP if you do not want messages from us.",
        "hi": "अगर मैसेज नहीं चाहिए, तो STOP लिखें।",
        "hinglish": "Agar messages nahi chahiye, toh STOP likhiye.",
        "ta": "மெசேஜ் வேண்டாம் என்றால் STOP என்று அனுப்புங்கள்.",
    },
    # Questions
    "ask_day": {
        "en": "We can come on {days}. Which day suits you, and which time: morning, afternoon or evening?",
        "hi": "हम {days} को आ सकते हैं। आपके लिए कौन सा दिन ठीक रहेगा, और कौन सा समय: सुबह, दोपहर या शाम?",
        "hinglish": "Hum {days} ko aa sakte hain. Aapke liye kaunsa din theek rahega, aur kaunsa time: subah, dopahar ya shaam?",
        "ta": "எங்களால் {days} அன்று வர முடியும். உங்களுக்கு எந்த நாள், எந்த நேரம் வசதியாக இருக்கும்: காலை, மதியம் அல்லது மாலை?",
    },
    "ask_slot": {
        "en": "Which time suits you on {day}: {slots}?",
        "hi": "{day} को आपके लिए कौन सा समय ठीक रहेगा: {slots}?",
        "hinglish": "{day} ko aapke liye kaunsa time theek rahega: {slots}?",
        "ta": "{day} அன்று எந்த நேரம் உங்களுக்கு வசதியாக இருக்கும்: {slots}?",
    },
    "ask_address": {
        "en": "Please send the full address: house number, street, landmark and 6-digit pincode.",
        "hi": "कृपया पूरा पता भेजें: मकान नंबर, गली या सड़क, लैंडमार्क और 6 अंकों का पिनकोड।",
        "hinglish": "Please poora address bhejiye: house number, street, landmark aur 6-digit pincode.",
        "ta": "தயவுசெய்து முழு முகவரியை அனுப்புங்கள்: வீட்டு எண், தெரு, லேண்ட்மார்க் மற்றும் 6 இலக்க பின்கோடு.",
    },
    "ask_house": {
        "en": "Please send the house or flat number and the street.",
        "hi": "कृपया मकान या फ़्लैट का नंबर और गली या सड़क का नाम भेजें।",
        "hinglish": "Please house ya flat number aur street ka naam bhejiye.",
        "ta": "தயவுசெய்து வீட்டு எண் அல்லது ஃப்ளாட் எண்ணையும் தெருப் பெயரையும் அனுப்புங்கள்.",
    },
    "ask_landmark": {
        "en": "Is there a landmark near you, for example a shop or a temple? If not, reply NO.",
        "hi": "क्या आपके पते के पास कोई लैंडमार्क है, जैसे दुकान या मंदिर? अगर नहीं, तो “नहीं” लिखें।",
        "hinglish": "Kya aapke address ke paas koi landmark hai, jaise dukaan ya mandir? Agar nahi, toh “Nahi” likhiye.",
        "ta": "உங்கள் முகவரிக்கு அருகில் ஏதாவது லேண்ட்மார்க் உள்ளதா, உதாரணமாக கடை அல்லது கோவில்? இல்லையென்றால் “இல்லை” என்று அனுப்புங்கள்.",
    },
    "ask_pincode": {
        "en": "Please send the 6-digit pincode.",
        "hi": "कृपया 6 अंकों का पिनकोड भेजें।",
        "hinglish": "Please 6-digit pincode bhejiye.",
        "ta": "தயவுசெய்து 6 இலக்க பின்கோடை அனுப்புங்கள்.",
    },
    "ask_other_pincode": {
        "en": "If the pincode is wrong, please send the right one. We can also bring the parcel to another address, then send us that address with its pincode. If you have none, reply NO, and our team will help you.",
        "hi": "अगर पिनकोड गलत है, तो सही पिनकोड भेजें। हम पार्सल किसी दूसरे पते पर भी ला सकते हैं, तब वह पता और उसका पिनकोड भेजें। अगर कोई दूसरा पता नहीं है, तो “नहीं” लिखें, हमारी टीम आपकी मदद करेगी।",
        "hinglish": "Agar pincode galat hai, toh sahi pincode bhejiye. Hum parcel kisi doosre address par bhi la sakte hain, tab woh address aur uska pincode bhejiye. Agar doosra address nahi hai, toh “Nahi” likhiye, humari team aapki madad karegi.",
        "ta": "பின்கோடு தவறாக இருந்தால், சரியானதை அனுப்புங்கள். வேறு முகவரிக்கும் பார்சலைக் கொண்டு வர முடியும், அப்படியென்றால் அந்த முகவரியையும் அதன் பின்கோடையும் அனுப்புங்கள். வேறு முகவரி இல்லையென்றால் “இல்லை” என்று அனுப்புங்கள், எங்கள் குழு உதவும்.",
    },
    "ask_city": {
        "en": "Which city is the pincode {pincode} in?",
        "hi": "पिनकोड {pincode} किस शहर का है?",
        "hinglish": "Pincode {pincode} kis city ka hai?",
        "ta": "{pincode} எந்த நகரத்தின் பின்கோடு?",
    },
    "ask_deliver_or_return": {
        "en": "Do you still want your {brand} parcel? YES: we bring it again. NO: we send it back.",
        "hi": "क्या आपको अपना {brand} पार्सल अब भी चाहिए? हाँ: हम दोबारा लाएँगे। नहीं: हम वापस भेज देंगे।",
        "hinglish": "Kya aapko apna {brand} parcel ab bhi chahiye? Haan: hum dobara laayenge. Nahi: hum wapas bhej denge.",
        "ta": "உங்கள் {brand} பார்சல் இன்னும் உங்களுக்கு வேண்டுமா? ஆம்: மீண்டும் கொண்டு வருவோம். இல்லை: திருப்பி அனுப்புவோம்.",
    },
    "ask_payment": {
        "en": "Would you like to pay the {amount} online instead of in cash?",
        "hi": "क्या {amount} नकद की जगह ऑनलाइन देना ठीक रहेगा?",
        "hinglish": "Kya {amount} cash ki jagah online pay karna theek rahega?",
        "ta": "{amount} தொகையை ரொக்கத்திற்குப் பதிலாக ஆன்லைனில் செலுத்த விரும்புகிறீர்களா?",
    },
    "confirm_return": {
        "en": "Shall we send the parcel back to {brand}? YES: we send it back. If someone at home ordered it, tell us and we will bring it again.",
        "hi": "क्या हम पार्सल {brand} को वापस भेज दें? हाँ: हम वापस भेज देंगे। अगर घर में किसी ने मँगाया है, तो हमें बताएँ, हम इसे दोबारा लाएँगे।",
        "hinglish": "Kya hum parcel {brand} ko wapas bhej dein? Haan: hum wapas bhej denge. Agar ghar mein kisi ne mangaya hai, toh humein bataiye, hum ise dobara laayenge.",
        "ta": "பார்சலை {brand} நிறுவனத்திற்குத் திருப்பி அனுப்பலாமா? ஆம்: திருப்பி அனுப்புவோம். வீட்டில் யாராவது ஆர்டர் செய்திருந்தால் சொல்லுங்கள், மீண்டும் கொண்டு வருவோம்.",
    },
    # Short sentences that can come before a question
    "sunday": {
        "en": "We do not deliver on Sundays.",
        "hi": "हम रविवार को डिलीवरी नहीं करते।",
        "hinglish": "Hum Ravivaar ko delivery nahi karte.",
        "ta": "ஞாயிற்றுக்கிழமைகளில் நாங்கள் டெலிவரி செய்வதில்லை.",
    },
    "too_far": {
        "en": "We can only come within the next 3 days.",
        "hi": "हम सिर्फ़ अगले 3 दिनों के अंदर आ सकते हैं।",
        "hinglish": "Hum sirf agle 3 din ke andar aa sakte hain.",
        "ta": "அடுத்த 3 நாட்களுக்குள் மட்டுமே எங்களால் வர முடியும்.",
    },
    "passed": {
        "en": "That time is already over.",
        "hi": "वह समय निकल चुका है।",
        "hinglish": "Woh time nikal chuka hai.",
        "ta": "அந்த நேரம் கடந்துவிட்டது.",
    },
    "bad_pincode": {
        "en": "{pincode} is not a full pincode, it needs 6 digits.",
        "hi": "{pincode} पूरा पिनकोड नहीं है, इसमें 6 अंक होने चाहिए।",
        "hinglish": "{pincode} poora pincode nahi hai, ismein 6 digit hone chahiye.",
        "ta": "{pincode} முழுமையான பின்கோடு அல்ல, அதில் 6 இலக்கங்கள் இருக்க வேண்டும்.",
    },
    "not_served": {
        "en": "Sorry, we do not deliver to {pincode}.",
        "hi": "माफ़ कीजिए, हम पिनकोड {pincode} पर डिलीवरी नहीं करते।",
        "hinglish": "Sorry, hum pincode {pincode} par delivery nahi karte.",
        "ta": "மன்னிக்கவும், {pincode} பகுதிக்கு நாங்கள் டெலிவரி செய்வதில்லை.",
    },
    "other_city": {
        "en": "This pincode is in {city}, but the parcel was going to {old_city}.",
        "hi": "यह पिनकोड {city} का है, लेकिन पार्सल {old_city} जा रहा था।",
        "hinglish": "Yeh pincode {city} ka hai, lekin parcel {old_city} ja raha tha.",
        "ta": "இந்தப் பின்கோடு {city} நகரத்தைச் சேர்ந்தது, ஆனால் பார்சல் {old_city} நகரத்திற்குச் செல்ல இருந்தது.",
    },
    "no_money_off": {
        "en": "Sorry, we cannot change the price or pay any money.",
        "hi": "माफ़ कीजिए, हम न तो कीमत बदल सकते हैं और न ही पैसे दे सकते हैं।",
        "hinglish": "Sorry, hum na toh price badal sakte hain aur na hi paise de sakte hain.",
        "ta": "மன்னிக்கவும், எங்களால் விலையை மாற்றவோ பணம் கொடுக்கவோ முடியாது.",
    },
    "bot": {
        "en": "I am Dellivery's automated assistant.",
        "hi": "मैं Dellivery का ऑटोमैटिक असिस्टेंट हूँ।",
        "hinglish": "Main Dellivery ka automated assistant hoon.",
        "ta": "நான் Dellivery-யின் தானியங்கி உதவியாளர்.",
    },
    "status": {
        "en": "Your {brand} parcel is with our local team. The last delivery did not work out.",
        "hi": "आपका {brand} पार्सल हमारी लोकल टीम के पास है। पिछली बार डिलीवरी नहीं हो पाई।",
        "hinglish": "Aapka {brand} parcel humari local team ke paas hai. Pichhli baar delivery nahi ho paayi.",
        "ta": "உங்கள் {brand} பார்சல் எங்கள் உள்ளூர் குழுவிடம் உள்ளது. கடந்த முறை டெலிவரி செய்ய முடியவில்லை.",
    },
    "parcel_is": {
        "en": "The parcel is in the name of {name}. Inside: {items}.",
        "hi": "यह पार्सल {name} के नाम पर है। इसमें है: {items}।",
        "hinglish": "Yeh parcel {name} ke naam par hai. Ismein hai: {items}.",
        "ta": "இந்தப் பார்சல் {name} என்ற பெயரில் உள்ளது. உள்ளே இருப்பது: {items}.",
    },
    "off_topic": {
        "en": "I can only help with your {brand} parcel.",
        "hi": "हम यहाँ सिर्फ़ आपके {brand} पार्सल से जुड़ी मदद कर सकते हैं।",
        "hinglish": "Hum yahan sirf aapke {brand} parcel se judi madad kar sakte hain.",
        "ta": "உங்கள் {brand} பார்சல் தொடர்பாக மட்டுமே என்னால் உதவ முடியும்.",
    },
    "unclear": {
        "en": "Sorry, I did not understand that.",
        "hi": "माफ़ कीजिए, यह समझ नहीं आया।",
        "hinglish": "Sorry, yeh samajh nahi aaya.",
        "ta": "மன்னிக்கவும், அது எனக்குப் புரியவில்லை.",
    },
    # What we show before we save something, one line each
    "please_check": {
        "en": "Please check:",
        "hi": "कृपया जाँच लें:",
        "hinglish": "Please check kar lijiye:",
        "ta": "தயவுசெய்து சரிபாருங்கள்:",
    },
    "line_delivery": {
        "en": "Delivery: {day}, {slot}",
        "hi": "डिलीवरी: {day}, {slot}",
        "hinglish": "Delivery: {day}, {slot}",
        "ta": "டெலிவரி: {day}, {slot}",
    },
    "line_address": {
        "en": "Address: {address}",
        "hi": "पता: {address}",
        "hinglish": "Address: {address}",
        "ta": "முகவரி: {address}",
    },
    "line_note": {
        "en": "Note for the courier: {note}",
        "hi": "कूरियर के लिए नोट: {note}",
        "hinglish": "Courier ke liye note: {note}",
        "ta": "கூரியருக்கான குறிப்பு: {note}",
    },
    "note_left_out": {
        "en": "We could not add your note for the courier. Please send it again in short, simple words, without names, phone numbers, addresses or payments.",
        "hi": "आपका नोट कूरियर के लिए नहीं जोड़ा जा सका। कृपया उसे छोटे और आसान शब्दों में फिर से भेजें, बिना नाम, नंबर, पते या भुगतान के।",
        "hinglish": "Aapka note courier ke liye add nahi ho paaya. Please ise chhote aur aasaan shabdon mein phir se bhejiye, bina naam, number, address ya payment ke.",
        "ta": "உங்கள் குறிப்பைக் கூரியருக்குச் சேர்க்க முடியவில்லை. பெயர், போன் நம்பர், முகவரி, பணம் பற்றிய விவரங்கள் இல்லாமல், சுருக்கமான எளிய வார்த்தைகளில் மீண்டும் அனுப்புங்கள்.",
    },
    "line_online": {
        "en": "Online payment: {amount}",
        "hi": "ऑनलाइन भुगतान: {amount}",
        "hinglish": "Online payment: {amount}",
        "ta": "ஆன்லைன் பேமெண்ட்: {amount}",
    },
    "is_this_right": {
        "en": "Is this right? Reply YES or NO.",
        "hi": "क्या यह सही है? “हाँ” या “नहीं” लिखें।",
        "hinglish": "Kya yeh sahi hai? “Haan” ya “Nahi” likhiye.",
        "ta": "இது சரியா? “ஆம்” அல்லது “இல்லை” என்று அனுப்புங்கள்.",
    },
    "late_night": {
        "en": "If you meant {other_day}, reply 2.",
        "hi": "अगर आपका मतलब {other_day} से है, तो 2 लिखें।",
        "hinglish": "Agar aapka matlab {other_day} se hai, toh 2 likhiye.",
        "ta": "நீங்கள் குறிப்பிட்டது {other_day} என்றால், 2 என்று அனுப்புங்கள்.",
    },
    "what_to_change": {
        "en": "What should we change? Please send the right day, time or address.",
        "hi": "क्या बदलना है? कृपया सही दिन, समय या पता भेजें।",
        "hinglish": "Kya badalna hai? Please sahi din, time ya address bhejiye.",
        "ta": "எதை மாற்ற வேண்டும்? தயவுசெய்து சரியான நாள், நேரம் அல்லது முகவரியை அனுப்புங்கள்.",
    },
    # After it is saved
    "done": {
        "en": "Done.",
        "hi": "हो गया।",
        "hinglish": "Ho gaya.",
        "ta": "முடிந்தது.",
    },
    "keep_cash": {
        "en": "Please keep {amount} ready in cash.",
        "hi": "कृपया {amount} नकद तैयार रखें।",
        "hinglish": "Please {amount} cash ready rakhiye.",
        "ta": "தயவுசெய்து {amount} ரொக்கத்தைத் தயாராக வைத்திருங்கள்.",
    },
    "link_comes": {
        "en": "Dellivery will send you the payment link.",
        "hi": "Dellivery की ओर से आपको भुगतान का लिंक मिलेगा।",
        "hinglish": "Dellivery ki taraf se aapko payment link milega.",
        "ta": "Dellivery உங்களுக்குப் பேமெண்ட் லிங்க் அனுப்பும்.",
    },
    "returned": {
        "en": "Done, the parcel goes back to {brand}.",
        "hi": "हो गया, पार्सल {brand} को वापस भेजा जाएगा।",
        "hinglish": "Ho gaya, parcel {brand} ko wapas bheja jaayega.",
        "ta": "முடிந்தது, பார்சல் {brand} நிறுவனத்திற்குத் திருப்பி அனுப்பப்படும்.",
    },
    "already": {
        "en": "Your delivery is booked for {day}, {slot}. To change it, send a new day.",
        "hi": "आपकी डिलीवरी {day}, {slot} के लिए बुक है। बदलने के लिए नया दिन भेजें।",
        "hinglish": "Aapki delivery {day}, {slot} ke liye book hai. Badalne ke liye naya din bhejiye.",
        "ta": "உங்கள் டெலிவரி பதிவு செய்யப்பட்டுள்ளது: {day}, {slot}. மாற்ற வேண்டுமென்றால், புதிய தேதியை அனுப்புங்கள்.",
    },
    # Endings
    "stopped": {
        "en": "Okay, we will not message you again.",
        "hi": "ठीक है, अब हम आपको मैसेज नहीं भेजेंगे।",
        "hinglish": "Theek hai, ab hum aapko message nahi bhejenge.",
        "ta": "சரி, இனி உங்களுக்கு மெசேஜ் அனுப்ப மாட்டோம்.",
    },
    "thanks": {
        "en": "Thank you!",
        "hi": "धन्यवाद!",
        "hinglish": "Thank you!",
        "ta": "நன்றி!",
    },
    "close_politely": {
        "en": "We are sorry for the trouble. To talk to our team, reply TEAM. To get no more messages, reply STOP.",
        "hi": "आपको हुई परेशानी के लिए हम माफ़ी चाहते हैं। हमारी टीम से बात करने के लिए TEAM लिखें। मैसेज बंद करने के लिए STOP लिखें।",
        "hinglish": "Aapko hui pareshani ke liye hum maafi chahte hain. Humari team se baat karne ke liye TEAM likhiye. Messages band karne ke liye STOP likhiye.",
        "ta": "உங்களுக்கு ஏற்பட்ட சிரமத்திற்கு வருந்துகிறோம். எங்கள் குழுவுடன் பேச, TEAM என்று அனுப்புங்கள். மெசேஜ்களை நிறுத்த, STOP என்று அனுப்புங்கள்.",
    },
    "to_team": {
        "en": "Our team will take over and reply to you here.",
        "hi": "अब हमारी टीम आगे की बात संभालेगी और आपको यहीं जवाब देगी।",
        "hinglish": "Ab humari team aage ki baat sambhalegi aur aapko yahin reply karegi.",
        "ta": "இனி எங்கள் குழு இதைக் கவனித்து, உங்களுக்கு இங்கேயே பதிலளிக்கும்.",
    },
    "saved_waiting": {
        "en": "We have noted this, but our system is slow right now. We will confirm here as soon as it is saved.",
        "hi": "हमने यह नोट कर लिया है, लेकिन हमारा सिस्टम अभी धीमा चल रहा है। सेव होते ही हम यहीं पुष्टि करेंगे।",
        "hinglish": "Humne yeh note kar liya hai, lekin humara system abhi slow chal raha hai. Save hote hi hum yahin confirm karenge.",
        "ta": "இதைக் குறித்துக்கொண்டோம், ஆனால் எங்கள் சிஸ்டம் இப்போது மெதுவாக உள்ளது. சேமிக்கப்பட்டதும் இங்கேயே உறுதிப்படுத்துவோம்.",
    },
    "other_language": {
        "en": "Sorry, we can only write in English, Hindi and Tamil. Our team will help you here.",
        "hi": "माफ़ कीजिए, हम सिर्फ़ अंग्रेज़ी, हिंदी और तमिल में लिख सकते हैं। हमारी टीम यहीं आपकी मदद करेगी।",
        "hinglish": "Sorry, hum sirf English, Hindi aur Tamil mein likh sakte hain. Humari team yahin aapki madad karegi.",
        "ta": "மன்னிக்கவும், எங்களால் ஆங்கிலம், இந்தி, தமிழ் ஆகிய மொழிகளில் மட்டுமே எழுத முடியும். எங்கள் குழு இங்கேயே உங்களுக்கு உதவும்.",
    },
    "reminder": {
        "en": "We are still waiting for your answer about your {brand} parcel.",
        "hi": "हमें अब भी आपके {brand} पार्सल के बारे में आपके जवाब का इंतज़ार है।",
        "hinglish": "Humein ab bhi aapke {brand} parcel ke baare mein aapke jawab ka intezaar hai.",
        "ta": "உங்கள் {brand} பார்சல் பற்றிய உங்கள் பதிலுக்காக இன்னும் காத்திருக்கிறோம்.",
    },
    # When the settings of the brand leave something to the desk, or switch a language off. See brands.py
    "team_address": {
        "en": "The address of a {brand} parcel can only be changed by our team.",
        "hi": "{brand} पार्सल का पता केवल हमारी टीम बदल सकती है।",
        "hinglish": "{brand} parcel ka address sirf humari team badal sakti hai.",
        "ta": "{brand} பார்சலின் முகவரியை எங்கள் குழு மட்டுமே மாற்ற முடியும்.",
    },
    "team_online": {
        "en": "Only our team can switch a {brand} parcel to online payment.",
        "hi": "{brand} पार्सल के लिए ऑनलाइन भुगतान केवल हमारी टीम शुरू कर सकती है।",
        "hinglish": "{brand} parcel ke liye online payment sirf humari team shuru kar sakti hai.",
        "ta": "{brand} பார்சலை ஆன்லைன் கட்டணத்திற்கு எங்கள் குழு மட்டுமே மாற்ற முடியும்.",
    },
    "team_return": {
        "en": "Only our team can send a {brand} parcel back.",
        "hi": "{brand} पार्सल केवल हमारी टीम वापस भेज सकती है।",
        "hinglish": "{brand} parcel sirf humari team wapas bhej sakti hai.",
        "ta": "{brand} பார்சலை எங்கள் குழு மட்டுமே திருப்பி அனுப்ப முடியும்.",
    },
    "only_languages": {
        "en": "You can go on writing in English. For your {brand} parcel, our answers come in: {languages}. For a person, reply TEAM.",
        "hi": "आप हिन्दी में लिखते रह सकते हैं। {brand} पार्सल के लिए हमारे जवाब इनमें आते हैं: {languages}। किसी व्यक्ति से बात करने के लिए TEAM लिखें।",
        "hinglish": "Aap Hinglish mein likhte reh sakte hain. {brand} parcel ke liye humare jawab inmein aate hain: {languages}. Kisi insaan se baat ke liye TEAM likhiye.",
        "ta": "நீங்கள் தமிழிலேயே எழுதலாம். {brand} பார்சலுக்கு எங்கள் பதில்கள் இவற்றில் வரும்: {languages}. எங்கள் குழுவுடன் பேச TEAM என்று எழுதுங்கள்.",
    },
    # The numbered menu, used when we did not understand the customer twice
    "menu": {
        "en": "Please reply with a number:",
        "hi": "कृपया कोई एक नंबर लिखें:",
        "hinglish": "Please koi ek number likhiye:",
        "ta": "தயவுசெய்து ஒரு எண்ணை அனுப்புங்கள்:",
    },
    "menu_yes": {
        "en": "Yes, that is right",
        "hi": "हाँ, यह सही है",
        "hinglish": "Haan, yeh sahi hai",
        "ta": "ஆம், இது சரி",
    },
    "menu_no": {
        "en": "No, change it",
        "hi": "नहीं, इसे बदल दें",
        "hinglish": "Nahi, ise badal dijiye",
        "ta": "இல்லை, இதை மாற்றுங்கள்",
    },
    "menu_again": {
        "en": "Deliver it again",
        "hi": "पार्सल दोबारा लाएँ",
        "hinglish": "Parcel dobara laaiye",
        "ta": "மீண்டும் டெலிவரி செய்யுங்கள்",
    },
    "menu_back": {
        "en": "Send it back",
        "hi": "पार्सल वापस भेज दें",
        "hinglish": "Parcel wapas bhej dijiye",
        "ta": "பார்சலைத் திருப்பி அனுப்புங்கள்",
    },
    "menu_cash": {
        "en": "Pay in cash at the door",
        "hi": "डिलीवरी के समय नकद भुगतान",
        "hinglish": "Delivery ke time cash payment",
        "ta": "டெலிவரியின்போது ரொக்கமாகச் செலுத்துங்கள்",
    },
    "menu_team": {
        "en": "Talk to our team",
        "hi": "हमारी टीम से बात करें",
        "hinglish": "Humari team se baat kijiye",
        "ta": "எங்கள் குழுவுடன் பேசுங்கள்",
    },
    "address_example": {
        "en": "For example: House 12, Gandhi Road, near the post office, 400013",
        "hi": "जैसे: मकान नंबर 12, गांधी रोड, पोस्ट ऑफ़िस के पास, 400013",
        "hinglish": "Jaise: House 12, Gandhi Road, post office ke paas, 400013",
        "ta": "உதாரணம்: வீட்டு எண் 12, காந்தி ரோடு, போஸ்ட் ஆபீஸ் அருகில், 400013",
    },
}

# The tone of a brand exchanges these texts. All questions and facts stay the same.
TONES: dict[Tone, dict[str, dict[Language, str]]] = {
    "neutral": {},
    "warm": {
        "hello": {
            "en": "Hi! 😊 Dellivery here.",
            "hi": "नमस्ते जी! 😊 हम Dellivery से हैं।",
            "hinglish": "Namaste ji! 😊 Hum Dellivery se hain.",
            "ta": "வணக்கம்! 😊 நாங்கள் Dellivery.",
        },
        "done": {
            "en": "Done! We are happy to help 😊",
            "hi": "हो गया! आपकी मदद करके अच्छा लगा 😊",
            "hinglish": "Ho gaya! Aapki madad karke achha laga 😊",
            "ta": "முடிந்தது! உங்களுக்கு உதவியதில் மகிழ்ச்சி 😊",
        },
        "to_team": {
            "en": "Do not worry, our team will help you right here.",
            "hi": "चिंता न करें, हमारी टीम यहीं आपकी मदद करेगी।",
            "hinglish": "Chinta mat kijiye, humari team yahin aapki madad karegi.",
            "ta": "கவலை வேண்டாம், எங்கள் குழு இங்கேயே உங்களுக்கு உதவும்.",
        },
    },
    "formal": {
        "hello": {
            "en": "Dear customer, this is Dellivery.",
            "hi": "आदरणीय ग्राहक, यह Dellivery का संदेश है।",
            "hinglish": "Aadarniya grahak, yeh Dellivery ka sandesh hai.",
            "ta": "மதிப்பிற்குரிய வாடிக்கையாளரே, இது Dellivery-யின் செய்தி.",
        },
        "done": {
            "en": "Done. Thank you for your confirmation.",
            "hi": "हो गया। पुष्टि के लिए धन्यवाद।",
            "hinglish": "Ho gaya. Confirmation ke liye dhanyavaad.",
            "ta": "முடிந்தது. உறுதிப்படுத்தியதற்கு நன்றி.",
        },
        "to_team": {
            "en": "Our team will look into this matter and reply to you in this chat.",
            "hi": "यह मामला हमारी टीम देखेगी और आपको इसी चैट में उत्तर देगी।",
            "hinglish": "Yeh maamla humari team dekhegi aur aapko isi chat mein uttar degi.",
            "ta": "இந்த விஷயத்தை எங்கள் குழு கவனித்து, இந்த உரையாடலில் உங்களுக்குப் பதில் அளிக்கும்.",
        },
    },
}

# The short call that confirms the phone of a visitor, see calls.py
SPOKEN_DIGITS = "शून्य एक दो तीन चार पाँच छह सात आठ नौ".split()
CODE_CALL = "नमस्ते! Dellivery के डेमो के लिए आपका कोड है, {code}। एक बार फिर, {code}। धन्यवाद!"

# What the agent says on the phone. Short, because nobody can read it again, and only in Hindi letters, because
# the voice reads what is written. It is a woman's voice. Everything the agent can say on a call must be here.
# Where there are several texts, the second time we say the second one, so that it does not sound like a machine.
CALL: dict[str, list[str]] = {
    "open_call": ["नमस्ते! Dellivery की ऑटोमैटिक कॉल है, आपके {brand} पार्सल के लिए। कॉल रिकॉर्ड हो रही है।"],
    "ask_day": [
        "पार्सल किस दिन लाएँ, और किस समय?",
        "तो आपको कौन सा दिन ठीक रहेगा, और सुबह, दोपहर या शाम?",
        "बस दिन और समय बता दीजिए।",
    ],
    "ask_slot": ["{day}, ठीक है। किस समय लाएँ, {slots}?", "और समय क्या रखें, {slots}?"],
    "please_check": ["अच्छा,", "ठीक है, तो", "जी,"],
    "line_delivery": ["{day}, {slot}।"],
    "is_this_right": ["यह ठीक रहेगा?", "अब सही है?", "पक्का कर दूँ?"],
    "no_problem": ["कोई बात नहीं।", "अच्छा, बदल देते हैं।"],
    "sunday": ["रविवार को डिलीवरी नहीं होती।"],
    "too_far": ["हम अगले तीन दिन में ही आ सकते हैं।"],
    "passed": ["वह समय तो निकल चुका है।"],
    "done": ["हो गया, डिलीवरी बुक है।"],
    "keep_cash": ["{amount} नकद तैयार रखिएगा।"],
    "already": ["आपकी डिलीवरी {day}, {slot} के लिए बुक है।"],
    "returned": ["पार्सल {brand} को वापस भेजा जा रहा है।"],
    "saved_waiting": ["मैंने नोट कर लिया है। पक्का होते ही चैट में बता देंगे। नमस्ते!"],
    "anything_else": ["क्या मैं आपकी और कोई मदद कर सकती हूँ?", "क्या कुछ और मदद चाहिए?"],
    "helpdesk": ["माफ़ कीजिए, यह जानकारी मेरे पास नहीं है। Dellivery हेल्पडेस्क से संपर्क कीजिए। नमस्ते!"],
    "thanks": ["धन्यवाद, नमस्ते!"],
    "bye": ["धन्यवाद, नमस्ते!"],
    "stopped": ["ठीक है, अब हम आपको न कॉल करेंगे, न मैसेज। नमस्ते!"],
    "to_team": ["हमारी टीम चैट में आपसे बात करेगी। नमस्ते!"],
    "out_of_time": ["बाकी बात हमारी टीम आपसे चैट में करेगी। नमस्ते!"],
    "other_language": ["माफ़ कीजिए, यह भाषा मुझे नहीं आती। हमारी टीम चैट में आपसे बात करेगी। नमस्ते!"],
    "close_politely": ["परेशानी के लिए माफ़ कीजिए। नमस्ते!"],
    "team_address": ["पता फ़ोन पर नहीं बदल सकता, कृपया चैट में लिखिए।"],
    "team_online": ["ऑनलाइन भुगतान के लिए कृपया चैट में लिखिए।"],
    "team_return": ["पार्सल वापस करने के लिए कृपया चैट में लिखिए।"],
    "link_comes": ["भुगतान का लिंक आपको मैसेज में मिलेगा।"],
    "no_money_off": ["माफ़ कीजिए, कीमत हम नहीं बदल सकते।"],
    "bot": ["मैं Dellivery की ऑटोमैटिक असिस्टेंट हूँ।"],
    "status": ["आपका पार्सल हमारी लोकल टीम के पास है।"],
    "parcel_is": ["यह {brand} का पार्सल है।"],
    "off_topic": ["मैं सिर्फ़ आपके पार्सल में मदद कर सकती हूँ।"],
    "unclear": ["माफ़ कीजिए, मैं समझ नहीं पाई।", "यह भी समझ नहीं आया, माफ़ कीजिए।"],
    "cut_off": ["जी, आपकी बात कट गई, फिर से बताइए।", "जी, बोलिए।"],
    "here": ["जी, मैं सुन रही हूँ।", "जी, बोलिए।"],
}
