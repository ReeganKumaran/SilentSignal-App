# Builds the Telegram text for a GitHub push event (input: $GITHUB_EVENT_PATH).
# Plain text only (no Markdown), so commit messages can't break formatting.
def short: .[0:7];
def firstline: (split("\n")[0]) | if length > 90 then .[0:87] + "..." else . end;
def plural($n; $w): "\($n) \($w)" + (if $n == 1 then "" else "s" end);

(.ref | sub("^refs/(heads|tags)/"; "")) as $branch
| (.pusher.name // .sender.login // "someone") as $who
| (.commits // []) as $commits
| ([$commits[] | (.added // [])    | length] | add // 0) as $added
| ([$commits[] | (.modified // []) | length] | add // 0) as $modified
| ([$commits[] | (.removed // [])  | length] | add // 0) as $removed
| if .deleted then
    "🗑 \(.repository.name): branch \($branch) deleted by \($who)"
  else
    ([ "📦 \(.repository.name) · \($branch) · pushed by \($who)" + (if .forced then " (force push)" else "" end),
       "",
       plural($commits | length; "commit") + ":"
     ]
     + [ $commits[-10:][] | "• \(.id | short) \(.message | firstline) — \(.author.name)" ]
     + (if ($commits | length) > 10 then ["  … and \(($commits | length) - 10) earlier"] else [] end)
     + [ "",
         "Files: +\($added) added, ~\($modified) changed, -\($removed) removed",
         (.compare // .head_commit.url // "")
       ]
    ) | join("\n")
  end
