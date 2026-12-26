"""Query handling shared by the relational note stores."""

import unicodedata
from typing import List

# Words that appear in most questions and say nothing about the subject.
STOP_WORDS = frozenset(
    "a about am an and any are as at be been but by can could d did do does for "
    "from had has have he her him his how i if in into is it its ll m me my no "
    "not of on or our re s she should so t than that the their them then there "
    "these they this those to us ve was we were what when where which who why "
    "will with would you your".split()
)


def search_terms(query: str) -> List[str]:
    """
    Split a query into distinct words worth searching for, in order

    Terms hold only letters, digits and combining marks, so stores can quote
    them safely. The list is empty when a query has nothing but stop words.
    """
    text = "".join(
        char if unicodedata.category(char)[0] in "LMN" else " "
        for char in query.lower()
    )
    return [term for term in dict.fromkeys(text.split()) if term not in STOP_WORDS]
