# Session notes and hidden messages

View → Session notes and the Notes button on the main status bar open a nonmodal
list. It retains the newest **300** notes, each with timestamp, source and text.
The 301st-entry test verifies that only the oldest note is discarded. Opening
the list marks its notes read; notes arriving while it is visible are read too.
The status button shows the current unread count. Notes are session data and do
not change the model, document revision, Undo stack, or saved project.

Main-window status notifications and diagnostic messages are connected. A
diagnostic immediately repeated on the status bar creates one note, preserving
the diagnostic's source. Threaded operations can queue an explicit notification
on the Qt thread. This does not reinterpret every per-panel progress label as a
message; remaining individual workflow integrations need their own checks.

Explicitly eligible information boxes offer a Don't show this again checkbox.
A caller may also make a routine question eligible; a required question is
never eligible by default. The exact answer selected by the user is retained,
and subsequent suppression records both the message and the remembered answer.
Adding or removing a possible answer requires the question to be shown again.
Failure and warning boxes cannot be hidden through this service. Existing file,
model-edit and automation approval guards are not automatically substituted.

Show all hidden messages again clears the preferences and reports how many
message types were restored. Only stable message keys and answer choices are
stored in this product's settings; session text and model paths are not stored
as suppression preferences. Malformed settings result in no hidden messages and
an explicit note. Settings persist across application restarts, while notes do
not. This is independent of the original application's settings.

The public reference manual R3.12 specifies 300 retained notes, remembered
answers, a nonmodal list and restoration of hidden boxes. The immutable scope's
301-entry check is the ring-buffer overflow case, not a 301-note product limit.

Validation includes native Qt modal checkbox selection, remembered answers,
required-question refusal, reopen, reset, readonly session state, the 301-entry
boundary, duplicate-status handling, corrupt settings and queued worker notes.
Whole original application/Windows parity remains open; this is not a complete
integration claim for every original message type.
