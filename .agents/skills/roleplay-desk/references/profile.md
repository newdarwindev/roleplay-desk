# Structured session context

Use the supplied résumé and vacancy to populate these fields. Mode 1 reads its own fictional profile. Modes 2 and 3 take one JSON object on standard input. Pass arguments through private in-memory input, never as command-line text. No real person is represented in this schema illustration.

~~~json
{
  "fictional": false,
  "resume": "<relevant text from the real résumé>",
  "candidate": {
    "fictional": false,
    "filename": "<basename of the résumé file or pasted text>",
    "name": "<candidate name>",
    "title": "<professional title>",
    "contacts": ["<candidate contact as supplied>"],
    "experience": [
      {"title": "<job title>", "company": "<employer>", "start": "<start date>", "end": "<end date or Present>"}
    ]
  }
}
~~~

Extract the name, job title, candidate contacts and roles in the original order, preserving the dates and their precision. Use an empty string or empty list for details that are absent. A supplied résumé and candidate name are required. For pasted text use a descriptive source label. Exclude the candidate's street address, private reference details, unnecessary personal details, document locations and access tokens. The Strix context popup displays these fields. Tell the user before capture that the context and interview transcript will be retained in a private, local SQLite history on Strix. The full résumé stays on the Mac. Keep the contact popup closed during screen sharing.

## Mode 2 additions

Add a top-level **highlight** containing the approved, verbatim excerpt of 3 or more words, at most 130 printable characters. The desk automatically attaches Northwind's fictional vacancy. Do not add a real vacancy.

## Mode 3 additions

Add each of these top-level fields to the object above.

~~~json
{
  "user_opened": true,
  "site": "https://<user-opened-site>",
  "job_description": "<actual job description from the site or supplied context>",
  "targets": ["drive", "slack"],
  "vacancy": {
    "fictional": false,
    "company": "<employer>",
    "title": "<role>",
    "summary": "<one sentence, at most 180 characters>"
  }
}
~~~

Pass just the HTTPS origin in **site**. The controller sends the candidate and compact vacancy to Strix under this session's key. Confirm the two items there using the résumé glyph. If the supplied field is wrong, stop before using it. Never write real inputs to the checkout or the public guide.

## Activity and history

The recording and display handle HTTPS, worker, caption, timing, snapshot, token estimate, rendering and encoding indicators. The operator supplies accurate status for their own work. Use the current recording ID for each command.

1. Request a needed still with the desk snapshot command. Read the returned local PNG. The panel shows the JPEG preview and allows paging through up to 60 stills for this take. Use the screen activity while interpreting it. No screen video goes to Strix.
2. Before a manual step use the command below with one job name and the busy state. Set done only after verifying the outcome. Use error on failure. Include the MP4 byte count for Drive. If an update cannot reach Strix, keep real delivery evidence and report the missing indicator. Never post twice to change a status.
3. Use screen for interpretation of a requested screenshot, review while inspecting the export, drive through the upload and checksum readback, and slack through link posting and readback. An elapsed timer is not proof of completion.

~~~sh
scripts/desk activity SESSION screen busy
scripts/desk activity SESSION screen done
scripts/desk activity SESSION review busy
scripts/desk activity SESSION review done
scripts/desk activity SESSION drive busy BYTES
scripts/desk activity SESSION drive done BYTES
scripts/desk activity SESSION slack busy
scripts/desk activity SESSION slack done
~~~

The history glyph is available between sessions. Use it to open a completed interview and page through its questions, suggested answers and microphone replies. The dossier glyph shows the context for that specific session. Playback is text only. Recorded media stays outside the history database.
