"""Month names and am/pm in English, Bengali and Hindi, as the speaking gate reads them. Pure functions on written text."""

from engine.response.speaking_calendar import (
    DayHalves,
    clock_halves,
    day_halves,
    is_month_name,
    months,
    same_day_halves,
    same_months,
    unsure_mays,
)


def test_english_months_need_a_capital_and_may_needs_a_number() -> None:
    assert months("Due 27 Jan 2026, then March, Sept. and December") == {1: 1, 3: 1, 9: 1, 12: 1}
    assert months("You may pay later. May I help you? Up to 12 may be chosen.") == {}
    assert months("Pay by 5 May, or in May 2026, or on May 5") == {5: 3}
    assert months("27/01/2026 and 2026-01-27") == {}


def test_bengali_and_hindi_months_are_read_with_their_spellings_and_endings() -> None:
    assert months("জানুয়ারি, জানুয়ারী, ফেব্রুয়ারির, মার্চে, মার্চের, এপ্রিলে") == {1: 2, 2: 1, 3: 2, 4: 1}
    assert months("5 মে, জুনের, জুলাইয়ে, আগস্ট, অগাস্টে") == {5: 1, 6: 1, 7: 1, 8: 2}
    assert months("সেপ্টেম্বরে, অক্টোবর, নভেম্বরের, ডিসেম্বর") == {9: 1, 10: 1, 11: 1, 12: 1}
    assert months("जनवरी, फ़रवरी, फरवरी, मार्च, अप्रैल, मई, जून") == {1: 1, 2: 2, 3: 1, 4: 1, 5: 1, 6: 1}
    assert months("जुलाई, अगस्त, सितंबर, सितम्बर, अक्टूबर, नवंबर, दिसम्बर") == {
        7: 1,
        8: 1,
        9: 2,
        10: 1,
        11: 1,
        12: 1,
    }


def test_words_that_only_look_like_a_month_are_not_months() -> None:
    assert months("জানুন, মার্চেন্ট, জুনিয়র, মেরামত, মেয়াদ, মেসেজ, ইমেইল") == {}
    assert months("शामिल, मईया, जूनियर") == {}


def test_a_precomposed_and_a_two_character_letter_are_the_same_month() -> None:
    assert months("জানু\u09dfারি") == months("জানু\u09af\u09bcারি") == {1: 1}


def test_clock_halves_are_read_after_a_time_only() -> None:
    assert clock_halves("from 10 am to 6 PM, or 10:30 a.m., or 5pm") == DayHalves(am=2, pm=2)
    assert clock_halves("I am here, the program, 12 amps") == DayHalves()


def test_day_halves_count_the_words_of_each_language() -> None:
    assert day_halves("সকালে, ভোর 4টা, দুপুরে, বিকেল, সন্ধ্যায়, রাতে") == DayHalves(am=2, pm=3, night=1)
    assert day_halves("सुबह, दोपहर, शाम को, रात में, शामिल") == DayHalves(am=1, pm=2, night=1)


def test_the_same_half_is_asked_only_when_the_source_has_a_clock_time() -> None:
    assert same_day_halves("Good morning.", "শুভ সকাল।")
    assert same_day_halves("Back by 5 pm.", "বিকেল 5টার মধ্যে।")
    assert same_day_halves("Back by 11 pm.", "রাত 11টার মধ্যে।")
    assert same_day_halves("Back by 2 am.", "রাত 2টার মধ্যে।")
    assert not same_day_halves("Back by 5 pm.", "সকাল 5টার মধ্যে।")
    assert not same_day_halves("Back by 5 pm.", "5টার মধ্যে।")
    assert not same_day_halves("From 10 am to 6 pm.", "বিকেল 10টা থেকে সন্ধ্যা 6টা।")


def test_a_capital_may_without_a_number_may_be_the_month_or_not() -> None:
    assert unsure_mays("Your statement for May is ready. May I help? Pay by 5 May.") == 2
    assert unsure_mays("you may choose") == 0
    assert same_months("Your statement for May is ready.", "आपका मई का statement तैयार है।")
    assert same_months("Your statement for May is ready.", "আপনার মে মাসের statement তৈরি।")
    assert same_months("May", "मई")
    assert same_months("May", "May")
    assert same_months("May I help you?", "क्या मैं मदद करूँ?")
    assert same_months("Pay by 5 May.", "May ki 5 tarikh tak bharein.")
    # One unsure May allows one month of May, not two, and never another month.
    assert not same_months("Your statement for May is ready.", "मई और मई")
    assert not same_months("Your statement for May is ready.", "आपका जून का statement तैयार है।")
    assert not same_months("Pay by 5 May.", "5 तारीख तक भरें।")
    assert not same_months("Due 27 Jan 2026.", "27 फ़रवरी 2026 तक।")


def test_a_single_word_is_a_month_name_in_any_case() -> None:
    assert all(is_month_name(word) for word in ("Jan", "may", "SEPT", "December"))
    assert not any(is_month_name(word) for word in ("Monthly", "Mayor", "Jan2026", ""))
