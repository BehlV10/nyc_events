"""Friend polls on a shared My Schedule. PROTOTYPE, switched off.

With ENABLED = False nothing on the site changes: the home page has no toggle and the privacy page says nothing
about polls. Turning it on needs the poll service deployed first (poll-worker/README.md).
"""
ENABLED = False


def share_tags(asset_prefix="", storage_prefix=""):
    """The "Let friends vote" toggle for the share window. New York only: other cities keep their own schedules."""
    if not ENABLED or storage_prefix:
        return ""
    return "".join(f'<script src="{asset_prefix}schedule/{name}"></script>\n' for name in ("poll.js", "poll-share.js"))


def privacy_item():
    if not ENABLED:
        return ""
    return """
  <li><strong>Friend polls.</strong> If you turn on "Let friends vote" when you share My Schedule, we store the
  events in it, the name you typed, and the first name and votes of each friend who votes. Anyone who has the link
  can see all of that, so share it only with people you'd tell. We don't ask for an email address or an account. A
  random key kept in your browser lets you change your vote; we store only a scrambled (hashed) form of it. Your IP
  address is checked for a moment to block spam and isn't stored. We delete a poll a day after its last event, or as
  soon as the person who made it deletes it, and you can take your own votes off at any time. Our host can keep a
  recovery copy for up to 30 days.</li>"""
