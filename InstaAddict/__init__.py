"""InstaAddict - Human-like Instagram bot powered by UIAutomator2"""

__version__ = "1.0.5"
__tested_ig_version__ = "457.0.0.55.73"

from InstaAddict.core.bot_flow import start_bot


def run(**kwargs):
    start_bot(**kwargs)
