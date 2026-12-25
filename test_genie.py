import genie

def test_detects_hinglish():
    assert genie.looks_hinglish("Kuch spicy chahiye, 300 ke andar")
    assert genie.looks_hinglish("mujhe biryani do")
    assert not genie.looks_hinglish("something spicy under 300")
    assert not genie.looks_hinglish("make it two")