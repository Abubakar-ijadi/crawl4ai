"""Weekly insurance-agent prospecting pipeline for Ijadi.

Finds US insurance agencies whose public reviews show phone-responsiveness
problems, verifies a publicly listed business email for each, drafts a
personalised email, and delivers the list to Google Sheets and Slack.

Research only: nothing in this package sends email to prospects.

Run with:  python -m prospecting.pipeline
"""
