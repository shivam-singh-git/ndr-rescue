"""Tests of the message rules, with examples copied from the pilot conversations."""

import unittest

from app import replies
from app.understand import answer_part, detect_language, keeps_order, may_confirm, time_parts, understand


class UnderstandTest(unittest.TestCase):
    """Intent, language and details."""

    def check_intent(self, intent, *texts):
        """Assert that every text has this intent."""
        for text in texts:
            self.assertEqual(understand(text)["intent"], intent, text)

    def check_details(self, text, **expected):
        """Assert the named keys of one result."""
        found = understand(text)
        self.assertEqual({key: found[key] for key in expected}, expected, text)

    def test_yes_and_no(self):
        """Pure yes and no words in four languages."""
        self.check_intent("yes", "Yes, correct", "Haan sahi hai", "हाँ, सही है", "ஆம், சரி", "theek hai")
        self.check_intent("no", "No", "nahi", "गलत", "இல்லை")

    def test_opt_out(self):
        """STOP and requests to stop messages."""
        self.check_intent("opt_out", "STOP", " stop. ", "stop bhejna band karo", "please unsubscribe me",
                          "मैसेज मत भेजो")

    def test_other_wordings_of_a_stop(self):
        """Requests to stop messages that do not say stop."""
        self.check_intent("opt_out", "message mat karo", "मैसेज मत करो", "sms band karo", "dont msg me",
                          "no more messages")

    def test_polite_yes(self):
        """Polite words may follow a yes, but are not one."""
        self.check_intent("yes", "Yes please", "Haan kar do", "Yes, thank you", "हाँ कर दो")
        self.check_intent("unclear", "please", "kar do")

    def test_thanks_is_a_yes(self):
        """Thanks confirm, in four languages."""
        self.check_intent("yes", "thanks", "thank you", "thx", "shukriya", "धन्यवाद", "शुक्रिया", "நன்றி")

    def test_polite_stop(self):
        """Filler words do not hide a STOP."""
        self.check_intent("opt_out", "Please stop", "Stop please", "stop it", "kindly stop now")

    def test_weekdays_and_dates(self):
        """A weekday or a date is a choice of a day."""
        self.check_details("Monday evening", intent="reattempt", weekday=0, slot="evening")
        self.check_details("शनिवार सुबह", weekday=5, slot="morning")
        for text in ("26th", "26 Dec", "Dec 26", "December 26", "date 26", "26 तारीख", "26 தேதி"):
            self.check_details(text, intent="reattempt", day_of_month=26)
        self.check_details("1st floor", intent="unclear", day_of_month=None)

    def test_answer_to_one_question(self):
        """Markers are dropped, a line1 needs a digit and long answers are cut."""
        self.assertEqual(answer_part("landmark", "next to SBI ATM"), "SBI ATM")
        self.assertEqual(answer_part("landmark", "SBI ATM के पास"), "SBI ATM")
        self.assertEqual(answer_part("line1", "12 MG Road"), "12 MG Road")
        self.assertIsNone(answer_part("line1", "MG Road"))
        self.assertEqual(answer_part("pincode", "it is 560038"), "560038")
        self.assertEqual(len(answer_part("landmark", "a" * 300)), 120)

    def test_inflected_tamil_online(self):
        """The word of our own opener is understood."""
        self.check_intent("prepaid", "பணம் இல்லை. ஆன்லைனில் செலுத்தலாமா?")

    def test_abuse(self):
        """Insults win over the word stop, and the brand name is not one."""
        self.check_intent("abusive", "You people are useless idiots, stop wasting my time",
                          "तुम लोग बेकार हो, परेशान मत करो।", "Tum log bekaar ho, dimaag mat khao")
        self.check_intent("unclear", "Is this from Bewakoof?")

    def test_promise_request(self):
        """Money off or back."""
        self.check_intent("promise_request", "Pehle refund do phir lunga", "Give me 20% off",
                          "தள்ளுபடி கொடுத்தால் வாங்குகிறேன்.")

    def test_rto_and_prepaid(self):
        """Not wanting the order and paying online."""
        self.check_intent("rto", "Nahi chahiye ab, wapas le jao", "I never ordered this. Cancel it.",
                          "இனி வேண்டாம், திருப்பி அனுப்புங்கள்.")
        self.check_intent("prepaid", "Cash nahi tha. Online pay kar sakta hoon kya?",
                          "नकद नहीं था। क्या मैं ऑनलाइन भुगतान कर सकता हूँ?")

    def test_reattempt(self):
        """Day and slot words, the longer phrase first."""
        self.check_details("Main ghar pe nahi tha, parso subah theek hai",
                           intent="reattempt", day_offset=2, slot="morning", language="hinglish")
        self.check_details("நாளை மறுநாள் மாலை அனுப்புங்கள்.", day_offset=2, slot="evening", language="ta")
        self.check_details("tomorrow", day_offset=1, slot=None)

    def test_english_address(self):
        """Lead-in, landmark and pincode are separated."""
        self.check_details(
            "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038",
            intent="address", line1="Flat 302, Shanti Apartments, Sector 21", landmark="SBI ATM",
            pincode="560038", language="en")

    def test_hindi_and_tamil_address(self):
        """The landmark marker comes after the landmark."""
        self.check_details(
            "पता गलत है। Plot 9, Lane 4, Shivaji Colony, Government school के पास, पिनकोड 80001",
            line1="Plot 9, Lane 4, Shivaji Colony", landmark="Government school", pincode="80001", language="hi")
        self.check_details(
            "முகவரி தவறு. B-17, Green Park Extension, Hanuman temple அருகில், பின்கோடு 600020",
            line1="B-17, Green Park Extension", landmark="Hanuman temple", pincode="600020")

    def test_pincode_only(self):
        """An apology is not an address line."""
        self.check_details("Sorry, it is 560038", intent="address", line1=None, landmark=None, pincode="560038")
        self.check_details("माफ़ कीजिए, 800012 है", line1=None, pincode="800012")

    def test_unclear(self):
        """Small talk is not understood, also when it holds a day word."""
        self.check_intent("unclear", "Aaj match kaun jeeta?", "आज मैच कौन जीता?", "Ek accha phone batao", "hello")

    def test_emoji(self):
        """Thumbs alone answer, and other emoji are dropped."""
        self.check_intent("yes", "👍", "✅ 👌", "yes 👍", "ok done 👍🏽")
        self.check_intent("no", "👎", "❌")
        self.check_intent("opt_out", "please stop 🙏")

    def test_no_yes_from_a_question_or_laughter(self):
        """Neither can confirm anything."""
        for text in ("do you confirm?", "correct？", "ha ha", "hahaha", "do you confirm", "you"):
            self.assertNotIn(understand(text)["intent"], ("yes", "no"), text)
        self.check_intent("yes", "ha", "haan haan", "thank you")

    def test_short_yes_and_no_with_fillers(self):
        """Extra polite words change nothing, and a negation wins."""
        self.check_intent("yes", "yes go ahead", "haan bhai", "yes it is", "हाँ जी बिल्कुल")
        self.check_intent("no", "no thanks", "sahi nahi hai", "not correct", "सही नहीं है")

    def test_stop_in_many_words(self):
        """Every language, also together with an insult."""
        self.check_intent("opt_out", "stop calling me", "do not text me", "message mat bhejiye", "संदेश मत भेजो",
                          "स्टॉप", "செய்தி அனுப்ப வேண்டாம்", "You are useless, stop messaging me", "bas stop kar do")

    def test_not_a_stop(self):
        """The words stop, mat and message alone ask for nothing."""
        for text in ("do not cancel, come tomorrow", "cancel mat karo", "message me the payment link",
                     "stop wasting my time"):
            self.assertNotEqual(understand(text)["intent"], "opt_out", text)

    def test_a_question_without_its_mark_is_not_a_yes(self):
        """It starts with "is", or with a laugh."""
        for text in ("is it done", "is this correct", "is it ok", "is that right", "is it confirmed", "ha ha ok"):
            self.assertNotIn(understand(text)["intent"], ("yes", "no"), text)
        self.check_intent("yes", "yes it is", "that is correct", "ha ji")

    def test_do_not_cancel_is_never_a_return(self):
        """A named time makes it a re-attempt, else it is unclear."""
        self.check_details("do not cancel, come tomorrow", intent="reattempt", conflict=True, day_offset=1)
        self.check_details("do not cancel, I will pay by UPI", intent="unclear", conflict=True)
        self.check_intent("unclear", "cancel mat karo", "रद्द मत करो")

    def test_a_thumbs_down_is_a_no_word(self):
        """Wherever it stands, and a STOP beside it still counts."""
        self.check_intent("no", "ok 👎", "❌ yes", "ha ✖️", "👍👎", "that is wrong 👎")
        self.assertNotEqual(understand("all good 👎")["intent"], "yes")
        self.check_intent("opt_out", "stop ❌")

    def test_whole_sentences_of_yes_and_no(self):
        """The closed lists, with the fillers set aside."""
        self.check_intent("yes", "that's right bhai", "all good", "yes that is correct please")
        self.check_intent("no", "that is not right", "this is wrong sir")
        self.check_intent("unclear", "that is it", "it is", "all ok is it")

    def test_a_laugh_is_never_a_yes(self):
        """Not for the rules and not for the LLM."""
        for text in ("ok ha ha", "yes haha", "ok hehe", "ok lol"):
            self.assertNotEqual(understand(text)["intent"], "yes", text)
            self.assertFalse(may_confirm(text), text)

    def test_certain_stop_is_only_stop_and_fillers(self):
        """F1.1: nothing else is said."""
        self.check_intent("opt_out", "stop", "स्टॉप", "ஸ்டாப்", "yes stop", "haan stop", "stop bhai", "stop sir",
                          "ok just stop now", "bas stop kar do")

    def test_certain_stop_by_unsubscribe(self):
        """F1.2: the word alone is enough, also in a longer message."""
        self.check_intent("opt_out", "unsubscribe", "I would like to unsubscribe from all of it")

    def test_certain_stop_by_a_phrase(self):
        """F1.3: whole words in this order, and Tamil as a part of the text."""
        self.check_intent("opt_out", "do not message me again", "please stop sending these", "remove my number",
                          "message mat bhejiye", "bhejna band karo", "संदेश बंद करो", "மெசேஜ் அனுப்பாதீர்கள்",
                          "செய்தி வேண்டாம்")

    def test_stop_maybe(self):
        """F2: a stop word and a messaging word, in any order. It asks for a second opinion."""
        for text in ("phone band tha, whatsapp karo", "mera phone band tha, message kar dena",
                     "phone band ho gaya tha message kar dena", "Too many messages, stop", "Stop, no messages",
                     "I don't want your messages", "message nahi chahiye", "बहुत मैसेज आ रहे हैं, बंद करो",
                     "घर बंद था, कल मैसेज करें", "messages band ho jane chahiye", "enough texts",
                     "மெசேஜ் நிறுத்துங்கள்"):
            self.check_details(text, intent="stop_maybe", conflict=True)

    def test_stop_maybe_keeps_the_day_and_slot(self):
        """F2: the day and slot are filled as for any message."""
        self.check_details("phone band tha, kal shaam whatsapp karna", intent="stop_maybe", day_offset=1,
                           slot="evening")

    def test_neither_stop_nor_maybe(self):
        """F3: one of the two words alone, or an insult, asks for nothing."""
        for text in ("do not cancel, come tomorrow", "cancel mat karo", "message me the payment link",
                     "dukaan band hai", "stop wasting my time", "I am at the bus stop", "band karo",
                     "मतलब मैसेज भेजो"):
            self.assertNotIn(understand(text)["intent"], ("opt_out", "stop_maybe"), text)

    def test_every_weekday_we_write(self):
        """The agent reads its own weekday names."""
        for names in replies.WEEKDAY_NAMES.values():
            self.assertEqual([understand(name)["weekday"] for name in names], list(range(7)), names)
        self.check_details("itwaar", weekday=6)
        self.check_details("ஞாயிற்றுக்கிழமை", weekday=6)

    def test_more_ways_to_say_do_not_cancel(self):
        """None of them is a return, and each asks for a second opinion."""
        for text in ("cancel nahi karna", "cancel na karo", "please never cancel", "why not cancel", "रद्द न करें",
                     "रद्द नहीं करना", "कैंसिल मत करो", "कैंसल मत करो", "ரத்து செய்ய வேண்டாம்", "ரத்து செய்யாதீர்கள்",
                     "ரத்து வேண்டாம்"):
            result = understand(text)
            self.assertNotEqual(result["intent"], "rto", text)
            self.assertTrue(result["conflict"], text)

    def test_only_a_few_emoji_may_stand_in_a_yes(self):
        """Any other emoji makes it no yes, also for the answer of the LLM."""
        for text in ("yes 🙏", "ok 👍🏽", "haan 😊", "ok ✔️", "ok 👏"):
            self.assertEqual(understand(text)["intent"], "yes", text)
            self.assertTrue(may_confirm(text), text)
        for text in ("ok ❓", "ok 🚫", "ok 🤔", "👍 🤔"):
            self.assertNotEqual(understand(text)["intent"], "yes", text)
            self.assertFalse(may_confirm(text), text)
        self.assertEqual(understand("please stop 🤔")["intent"], "opt_out")

    def check_keeps_order(self, *texts):
        """Each is never a return, and asks for a second opinion."""
        for text in texts:
            result = understand(text)
            self.assertNotEqual(result["intent"], "rto", text)
            self.assertTrue(result["conflict"], text)

    def test_a_no_after_the_cancel_word_keeps_the_order(self):
        """Whatever follows it, and across a mark."""
        self.check_keeps_order(
            "cancel nahi karna", "cancel na karo", "cancel na kijiye", "maine cancel nahi kiya",
            "cancel nahi hona chahiye", "order cancel nahi, deliver it", "Cancel? Nahi karna", "cancel, mat karo",
            "Cancel? Nahi bhejo", "cancel? nahi bhejna hai", "Cancel? Nahi bhejo kal", "Cancel? No, deliver it",
            "cancel order mat karo", "cancel, mat bhejo", "cancel karo na")

    def test_a_no_before_the_cancel_word_keeps_the_order(self):
        """Also in another sentence: the order of the words plays no part."""
        self.check_keeps_order("please never cancel", "mat karo cancel", "nahi karna cancel", "nahi cancel karo",
                               "I will not. Cancel it", "I will not\nCancel it")

    def test_english_refusals_to_cancel_keep_the_order(self):
        """With and without the apostrophe."""
        self.check_keeps_order("I do not want to cancel", "I don’t want to cancel", "no need to cancel",
                               "I didn't cancel", "you cant cancel", "it cannot be cancelled")

    def test_hindi_and_mixed_scripts_keep_the_order(self):
        """Every cancel word takes every "no", also one that is typed together with the verb."""
        self.check_keeps_order(
            "रद्द न करें", "रद्द मत करो", "कैंसिल नहीं करना", "कैंसल ना करो", "cancel नहीं करना", "रद्द nahi karna",
            "रद्द नहीँ करना", "रद्द नहींकरना", "रद्द? नहीं भेजो", "रद्द नको", "रद्द न\u200c")

    def test_tamil_refusals_to_cancel_keep_the_order(self):
        """The five phrases of the SPEC."""
        self.check_keeps_order("ரத்து செய்ய வேண்டாம்", "ரத்து செய்யாதீர்கள்", "ரத்து வேண்டாம்", "ரத்து பண்ணாதீங்க",
                               "ரத்து பண்ண வேண்டாம்")

    def test_a_mark_that_touches_a_word_does_not_hide_it(self):
        """Bold, dashes, double marks and invisible characters end a word."""
        self.check_keeps_order(
            "please do *not* cancel", "cancel *mat* karo", "_not_ cancel", "Cancel? No—deliver it",
            "cancel nahi–deliver karo", "cancel nahi‼️", "Cancel NAHI‼️", "cancel nahi⁉️", "cancel nahi~",
            "cancel nahi&deliver karo", "'not' cancel", "cancel nahi\u200b", "cancel nahi\u200e", "do not *cancel*")

    def test_other_apostrophes_are_read_as_one(self):
        """However the apostrophe of "don't" is typed."""
        self.check_keeps_order("don`t cancel", "don‘t cancel", "don′t cancel", "don´t cancel")

    def test_not_wanting_it_cancelled_keeps_the_order(self):
        """The "no" of "don't want" counts, whatever stands between it and the cancel word."""
        self.check_keeps_order("I don't want it cancelled", "I do not want this cancelled",
                               "I don't want this order cancelled", "I dont want it to be canceled")

    def test_not_wanting_it_and_cancel_it_is_unsure(self):
        """Accepted on purpose: it is no longer a plain return."""
        self.check_details("I don't want it, cancel it", intent="unclear", conflict=True)

    def test_a_refusal_of_the_order_is_still_a_return(self):
        """Its "no" does not count."""
        for text in ("Cancel. Nahi chahiye", "cancel, nahi chahiye mujhe", "please cancel, nahi lena",
                     "रद्द, नहीं चाहिए", "cancel nahi chahiye", "cancel nahi lena", "cancel नहीं चाहिए",
                     "I never ordered this. Cancel it.", "Maine order hi nahi kiya. Cancel karo",
                     "not interested, cancel", "nahi chahiye nahi chahiye, cancel"):
            self.check_details(text, intent="rto", conflict=False)

    def test_a_refusal_phrase_counts_only_as_whole_words(self):
        """And a second "no" beside it still keeps the order."""
        self.check_keeps_order("cancel nahi lenaa", "I don't want items cancelled", "cancel mat karo, nahi chahiye")

    def test_a_no_without_a_cancel_word_is_not_about_cancelling(self):
        """Nothing is there to keep."""
        for text in ("nahi chahiye, wapas le jao", "do not want it", "kal nahi, parso"):
            self.assertFalse(keeps_order(text), text)

    def test_other_symbols_are_never_a_yes(self):
        """Not for the rules and not for the LLM."""
        for text in ("ok ⁉️", "ok ‼️", "ok ↔️", "ok #️⃣", "ok ◽"):
            self.assertNotEqual(understand(text)["intent"], "yes", text)
            self.assertFalse(may_confirm(text), text)

    def test_letters_and_plain_punctuation_stay_a_yes(self):
        """Also with marks of Hindi and Tamil."""
        for text in ("Yes, correct…", "ठीक है।", "ok…", "haan 👍🏽", "“yes”", "ok.", "ஆம், சரி"):
            self.assertEqual(understand(text)["intent"], "yes", text)
            self.assertTrue(may_confirm(text), text)

    def test_hindi_needs_whole_words(self):
        """A day or slot inside another word is not one."""
        for text in ("निकल गया क्या", "गुजरात से हूँ"):
            self.check_details(text, intent="unclear", day_offset=None, slot=None)

    def test_dates_in_digits(self):
        """Day and month, but not a range or an impossible month."""
        for text in ("28/12", "28-12", "28.12.2026", "come on 28/12."):
            self.check_details(text, intent="reattempt", day_of_month=28)
        for text in ("13/13", "between 4-6 pm", "in 2-3 days"):
            self.assertIsNone(time_parts(text)["day_of_month"], text)
        self.assertIsNone(time_parts("Flat 4/12, MG Road, 560038")["day_of_month"])

    def test_clock_times(self):
        """A time gives the slot, unless a slot word is there."""
        for text, slot in (("12 am", "morning"), ("11:59", "morning"), ("12 pm", "afternoon"), ("16:59", "afternoon"),
                           ("17:00", "evening"), ("6 p.m.", "evening"), ("morning, not 6 pm", "morning")):
            self.assertEqual(time_parts(text)["slot"], slot, text)
        self.check_details("come at 10 am", intent="reattempt", slot="morning", day_offset=None)
        self.assertIsNone(time_parts("6 baje")["slot"])

    def test_short_and_long_numbers(self):
        """5 or 7 digits are a pincode only next to an address word."""
        self.check_intent("unclear", "where is my order 1234567")
        self.check_details("pin 56003", intent="address", pincode="56003")

    def test_language(self):
        """No letters or STOP keeps the old language."""
        self.assertIsNone(detect_language("560038"))
        self.assertIsNone(detect_language("STOP"))
        self.assertEqual(detect_language("Ek accha phone batao"), "hinglish")
