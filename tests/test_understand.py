"""Tests of the message rules, with examples copied from the pilot conversations."""

import unittest

from app.understand import answer_part, detect_language, understand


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

    def test_language(self):
        """No letters or STOP keeps the old language."""
        self.assertIsNone(detect_language("560038"))
        self.assertIsNone(detect_language("STOP"))
        self.assertEqual(detect_language("Ek accha phone batao"), "hinglish")
