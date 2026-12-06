# BEGIN secret-scan (source: hooks/secret_scan.sh; tests/test_skill_hooks.py keeps every copy equal)
# secret_in TEXT: status 0 when TEXT holds a credential-shaped value (STANDARD 1.2.0 §6.7), read line by line and again with
# its line breaks read as blanks, as the SDK's and the TypeScript rules read whitespace (password:<newline>value).
# secret_lines TEXT: the same rules, each line read on its own; a caller that joins texts read apart joins them with line
# breaks, each text given once as it is and once with its own line breaks read as blanks.
# secret_values TEXT [bytes]: what the rules whose match may hold whitespace find in TEXT, one per line, each line read on
# its own: the match, or the value a rule reads out of it; a caller that compares what two texts hold passes bytes, so that
# a character past ASCII is read as written (each of its bytes counted) and two values compare as written.
# Each reads TEXT with the JSON escapes some encoders write decoded (secret_decoded), and secret_lines first looks for a
# value the layer holds itself (secret_held).
# The shapes of keys and tokens (the first two may hold whitespace; a blank before a Bearer token may be percent-encoded,
# %20, %09, %0A or %0D, as a URL's query writes a header's value)
SECRET_SPACED='-----BEGIN [A-Z ]*PRIVATE KEY( BLOCK)?-----|[Bb]earer([[:space:]]|%20|%09|%0[aAdD])+[A-Za-z0-9._~+/=-]{20,}'
# sk- is read only where a token starts, not after an ASCII letter or digit, since its two letters end common words
# (task-, risk-, disk-): after another character, or after the percent escape (%22, %3A, %20) or the JSON escape
# (\u0022, \b, \f) of one; the longer prefixes are read anywhere
SECRET_ERE="$SECRET_SPACED"'|(AKIA|ASIA)[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,}|xox[abprs]-[A-Za-z0-9-]{10,}|(^|[^A-Za-z0-9]|(%|\\u00)([01][0-9A-Fa-f]|2[0-9A-Fa-f]|3[A-Fa-f]|40|5[B-Fb-f]|60|7[B-Fb-f])|\\[bf])sk-[A-Za-z0-9_-]{20,}|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}'
# ... and service tokens by their prefix (Stripe, Google, GitLab, npm, Vault, SendGrid) and a Slack webhook's path
SECRET_ERE="$SECRET_ERE"'|[rs]k_(live|test)_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{35}|glpat-[0-9A-Za-z_-]{20,}|npm_[A-Za-z0-9]{36}|hv[sbr]\.[A-Za-z0-9_-]{24,}|SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}|hooks\.slack\.com/services/T[A-Za-z0-9]+/B[A-Za-z0-9]+/[A-Za-z0-9]{16,}'
# A signed URL's signature, read in any letter case (grep -i): the value, 16 or more characters, of an X-Amz-Signature
# (S3 SigV4), X-Goog-Signature (Cloud Storage), sig (Azure SAS) or Signature (S3 SigV2, CloudFront) query parameter, read
# only after ? or & (as themselves, percent-encoded, as their JSON escapes, or & as HTML writes it: &amp;, &#38;, &#x26;),
# so prose such as signature= is not read; the value stops at & and ? in any of those forms (%26, %3F)
SECRET_SIGNED='([?&]|%3F|%26|\\u00(3F|26)|&amp;|&#38;|&#x26;)(x-amz-signature|x-goog-signature|sig|signature)(=|%3D|\\u003D)([A-Za-z0-9._~+/=-]|\\/|%([014-9A-F][0-9A-F]|2[0-57-9A-F]|3[0-9A-E])){16,}'
SECRET_KEY='(password|passwd|passphrase|pwd|secret|secret[_-]?key|token|api[_-]?key|access[_-]?key|client[_-]?secret|private[_-]?key|account[_-]?key|signing[_-]?key|encryption[_-]?key|hmac[_-]?key|master[_-]?key|credential)'
# A quote, or an escaped one (\" in JSON text inside a JSON string)
SECRET_Q="\\\\*[\"']"
# A command's option named for a credential (--password, --api-key), and a user option (curl -u user:password; a user of at most 256 characters, so no run is read again from each of its positions; written {0,255} and one more, since BSD grep refuses a count over 255)
SECRET_OPT="(^|[^A-Za-z0-9_-])--([A-Za-z0-9]+[_-])*$SECRET_KEY"
SECRET_SEP="([[:space:]]+($SECRET_Q)?|=($SECRET_Q)?|($SECRET_Q)?[[:space:]]*,[[:space:]]*$SECRET_Q)"
SECRET_USER="(^|[^A-Za-z0-9_-])(-[uU]$SECRET_SEP?|--(proxy-)?user$SECRET_SEP)[^[:space:]:\"'\\\\]{0,255}[^[:space:]:\"'\\\\]?:"
# curl's cookie option (-b, --cookie), up to its value, and up to the quote its value opens with
SECRET_COOKIE_OPT="(^|[^A-Za-z0-9_-])(-b$SECRET_SEP?|--cookie$SECRET_SEP)"
SECRET_COOKIE_OPTQ="(^|[^A-Za-z0-9_-])(-b([[:space:]]+|=|($SECRET_Q)?[[:space:]]*,[[:space:]]*)?|--cookie([[:space:]]+|=|($SECRET_Q)?[[:space:]]*,[[:space:]]*))$SECRET_Q"
# A quoted value with no whitespace, 8 or more characters, assigned or given to a credential option
SECRET_QUOTED="$SECRET_KEY($SECRET_Q)?[[:space:]]*(:=?|=>?)[[:space:]]*$SECRET_Q[^[:space:]\"']{8,}[\"']|$SECRET_OPT([[:space:]]+|($SECRET_Q)?[[:space:]]*,[[:space:]]*)$SECRET_Q[^-[:space:]\"'][^[:space:]\"']{7,}[\"']"
# The rules are ASCII, read byte by byte (LC_ALL=C, in a subshell): a multibyte locale sends some of them to a matcher whose time grows with the square of the text.
# A text holding a byte past ASCII is read with each UTF-8 continuation byte deleted (secret_decoded), so a character is one byte
# and a value's length is counted in characters, as the SDK's and the TypeScript rules count it
SECRET_HIGH="$(printf '[\200-\377]')"
# secret_held TEXT: status 0 when TEXT holds, as written, the value of AUDIT_HMAC_KEY (the key the plugin's audit log is
# signed with) or of SECRET_HELD (a value the calling hook holds itself), 4 characters or more: a host recognises the
# credentials it holds itself (STANDARD 1.2.0 §6.7)
secret_held() (
  LC_ALL=C
  export LC_ALL
  for SECRET_VALUE in "${AUDIT_HMAC_KEY:-}" "${SECRET_HELD:-}"; do
    SECRET_CHARS="$SECRET_VALUE"
    case "$SECRET_VALUE" in *$SECRET_HIGH*) SECRET_CHARS="$(printf '%s.' "$SECRET_VALUE" | tr -d '\200-\277')" && SECRET_CHARS="${SECRET_CHARS%.}" ;; esac
    [ "${#SECRET_CHARS}" -ge 4 ] || continue
    case "$1" in *"$SECRET_VALUE"*) return 0 ;; esac
  done
  return 1
)
# secret_decoded TEXT: TEXT with the JSON escapes some encoders write for characters the rules read decoded, \u0022 and
# \u0027 as an escaped quote (\" and \'), \u0026, \u002b, \u003c, \u003d and \u003e (Go's, Gson's and .NET's HTML-safe
# escapes, in either case) as the character, \/ (PHP's) as /, and an escaped line break or tab (\n, \r, \t) as a blank,
# as a line break is read; the SDK's and the TypeScript rules decode the same; and, unless the second argument is bytes,
# each UTF-8 continuation byte deleted, so a character past ASCII is one byte (its first)
secret_decoded() (
  LC_ALL=C
  export LC_ALL
  printf '%s' "$1" | sed -e 's/\\u0022/\\"/g' -e "s/\\\\u0027/\\\\'/g" -e 's/\\u0026/\&/g' -e 's/\\u002[bB]/+/g' \
    -e 's/\\u003[cC]/</g' -e 's/\\u003[dD]/=/g' -e 's/\\u003[eE]/>/g' -e 's#\\/#/#g' -e 's/\\[nrt]/ /g' |
    if [ "${2:-}" = bytes ]; then cat; else tr -d '\200-\277'; fi
)
# secret_cookie_lines TEXT [bytes]: TEXT decoded as secret_decoded decodes it, but for an escaped line break or tab, kept
# as one, with a line break read as the SDK's and the TypeScript rules read one (a CR and an LF, an LF, or a CR alone,
# each of the CR and the LF real or escaped),
# and with each line that starts with a space or a tab joined to the line before it (obs-fold, RFC 9112): the
# Cookie rule reads a header's value to the end of its line and the lines that continue it, and no further (the
# maintainer's decision of 4 December 2026), as the SDK's and the TypeScript rules read it
secret_cookie_lines() (
  LC_ALL=C
  export LC_ALL
  printf '%s' "$1" | sed -e 's/\\u0022/\\"/g' -e "s/\\\\u0027/\\\\'/g" -e 's/\\u0026/\&/g' -e 's/\\u002[bB]/+/g' \
    -e 's/\\u003[cC]/</g' -e 's/\\u003[dD]/=/g' -e 's/\\u003[eE]/>/g' -e 's#\\/#/#g' \
    -e "s/\\\\t/$(printf '\t')/g" -e "s/\\\\r/$(printf '\r')/g" -e "s/\\\\n/$(printf '\001')/g" |
    tr '\001' '\n' |
    awk 'BEGIN { ORS = "" } { sub(/\r$/, ""); n = split($0, part, "\r"); if (n == 0) part[n = 1] = ""; for (i = 1; i <= n; i++) { line = part[i]; if (NR > 1 || i > 1) { if (line ~ /^[ \t]/) { sub(/^[ \t]+/, "", line); print " " } else print "\n" } print line } } END { print "\n" }' |
    if [ "${2:-}" = bytes ]; then cat; else tr -d '\200-\277'; fi
)
secret_values() (
  LC_ALL=C
  export LC_ALL
  SECRET_RAW="$1"
  case "$1" in
    *'\u00'* | *'\/'* | *'\n'* | *'\r'* | *'\t'* | *$SECRET_HIGH*)
      SECRET_TEXT="$(secret_decoded "$1" "${2:-}")" || { echo '(unread)'; return 0; }
      set -- "$SECRET_TEXT"
      ;;
  esac
  printf '%s' "$1" | grep -Eo -- "$SECRET_SPACED"
  printf '%s' "$1" | grep -Eio -- "$SECRET_QUOTED"
  # An Authorization header's value, 8 or more characters with letters and digits
  printf '%s' "$1" | grep -Eio -- "(proxy-)?authorization($SECRET_Q)?[[:space:]]*[:=][[:space:]]*($SECRET_Q)?((basic|bearer|token|digest|negotiate)[[:space:]]+)?[A-Za-z0-9._~+/=-]{8,}" |
    sed -E "s/^[^:=]*[:=][[:space:]]*(\\\\*[\"'])?//" |
    sed -E 's/^([Bb][Aa][Ss][Ii][Cc]|[Bb][Ee][Aa][Rr][Ee][Rr]|[Tt][Oo][Kk][Ee][Nn]|[Dd][Ii][Gg][Ee][Ss][Tt]|[Nn][Ee][Gg][Oo][Tt][Ii][Aa][Tt][Ee])[[:space:]]+//' |
    grep -E '[0-9]' | grep -E '[A-Za-z]'
  # ... or after any other scheme (ApiKey, SSWS, Bot) and spaces: the first word may be the scheme or the credential, so both readings count
  printf '%s' "$1" | grep -Eio -- "(proxy-)?authorization($SECRET_Q)?[[:space:]]*[:=][[:space:]]*($SECRET_Q)?[A-Za-z][A-Za-z0-9._-]* +[A-Za-z0-9._~+/=-]{8,}" |
    sed -E 's/^.* //' | grep -E '[0-9]' | grep -E '[A-Za-z]'
  # A header's or credential's value given as a name/value pair, or a tuple of exactly two, in text: 8 or more characters with letters and digits
  printf '%s' "$1" | grep -Eio -- "[\"'][^[:space:]\"'\\\\]*($SECRET_KEY|authorization|cookies?)$SECRET_Q[[:space:]]*,[[:space:]]*($SECRET_Q)?value($SECRET_Q)?[[:space:]]*[:=][[:space:]]*$SECRET_Q((basic|bearer|token|digest|negotiate)[[:space:]]+)?[A-Za-z0-9._~+/=-]{8,}|[[(][[:space:]]*\\\\*[\"'][^[:space:]\"'\\\\]*($SECRET_KEY|authorization|cookies?)$SECRET_Q[[:space:]]*,[[:space:]]*$SECRET_Q((basic|bearer|token|digest|negotiate)[[:space:]]+)?[A-Za-z0-9._~+/=-]{8,}$SECRET_Q[[:space:]]*[])]" |
    sed -E "s/\\\\*[\"'][[:space:]]*[])]\$//; s/^.*[:=,][[:space:]]*\\\\*[\"']//" |
    sed -E 's/^([Bb][Aa][Ss][Ii][Cc]|[Bb][Ee][Aa][Rr][Ee][Rr]|[Tt][Oo][Kk][Ee][Nn]|[Dd][Ii][Gg][Ee][Ss][Tt]|[Nn][Ee][Gg][Oo][Tt][Ii][Aa][Tt][Ee])[[:space:]]+//' |
    grep -E '[0-9]' | grep -E '[A-Za-z]'
  # ... and the same after any other scheme
  printf '%s' "$1" | grep -Eio -- "[\"'][^[:space:]\"'\\\\]*($SECRET_KEY|authorization|cookies?)$SECRET_Q[[:space:]]*,[[:space:]]*($SECRET_Q)?value($SECRET_Q)?[[:space:]]*[:=][[:space:]]*$SECRET_Q[A-Za-z][A-Za-z0-9._-]* +[A-Za-z0-9._~+/=-]{8,}|[[(][[:space:]]*\\\\*[\"'][^[:space:]\"'\\\\]*($SECRET_KEY|authorization|cookies?)$SECRET_Q[[:space:]]*,[[:space:]]*$SECRET_Q[A-Za-z][A-Za-z0-9._-]* +[A-Za-z0-9._~+/=-]{8,}$SECRET_Q[[:space:]]*[])]" |
    sed -E "s/\\\\*[\"'][[:space:]]*[])]\$//; s/^.* //" |
    grep -E '[0-9]' | grep -E '[A-Za-z]'
  # A user option's password (curl -u user:password), 8 or more characters with letters and digits
  printf '%s' "$1" | grep -Eo -- "$SECRET_USER[^[:space:]\"'\\\\]{8,}" |
    sed -E 's/^[^:]*://' | grep -E '[0-9]' | grep -E '[A-Za-z]'
  # An unquoted value of 12 or more characters with letters and digits, assigned or given to a credential option
  printf '%s' "$1" | grep -Eio -- "$SECRET_OPT[[:space:]]+[^-[:space:]\"'][^[:space:]\"']{11,}" |
    sed -E 's/^.*[[:space:]]//' | grep -E '[0-9]' | grep -E '[A-Za-z]'
  printf '%s' "$1" | grep -Eio -- "$SECRET_KEY($SECRET_Q)?[[:space:]]*(:=?|=>?)[[:space:]]*[^[:space:]\"']{12,}" |
    sed -E 's/^[^:=]*(:=?|=>?)[[:space:]]*//' | grep -E '[0-9]' | grep -E '[A-Za-z]'
  # A .netrc entry's password (machine <host> login <user> password <value>), 8 or more characters with letters and digits
  printf '%s' "$1" | grep -Eo -- "(^|[^A-Za-z0-9_-])(machine|login|account|default)[[:space:]]+([^[:space:]]+[[:space:]]+)?password[[:space:]]+[^[:space:]\"']{8,}" |
    sed -E 's/^.*[[:space:]]//' | grep -E '[0-9]' | grep -E '[A-Za-z]'
  # A cookie (name=value) in a Cookie or Set-Cookie header's value (to the end of its line or its closing quote), or in
  # curl's cookie option's value (holding a name and = in its first 64 characters; quoted, or to a blank): a value of 8 or
  # more token characters with letters and digits, a Set-Cookie attribute aside
  {
    [ -n "${SECRET_FOLDED_PASS:-}" ] || secret_cookie_lines "$SECRET_RAW" "${2:-}" |
      grep -Eio -- "(set-)?cookie($SECRET_Q)?[[:space:]]*[:=][[:space:]]*($SECRET_Q)?[^[:space:]\"'\\\\][^[:cntrl:]\"'\\\\]*" |
      sed -E "s/^[^:=]*[:=][[:space:]]*(\\\\*[\"'])?//"
    printf '%s' "$1" | grep -Eo -- "$SECRET_COOKIE_OPTQ[^[:cntrl:]\"'\\\\=]{0,64}=[^[:cntrl:]\"'\\\\]*" |
      sed -E "s/^.?(-b|--cookie)([[:space:]]+|=|(\\\\*[\"'])?[[:space:]]*,[[:space:]]*)?\\\\*[\"']//"
    printf '%s' "$1" | grep -Eo -- "$SECRET_COOKIE_OPT[^[:space:]\"'\\\\=]{0,64}=[^[:space:]\"'\\\\]*" |
      sed -E "s/^(.?-b|.?--cookie)([[:space:]]+(\\\\*[\"'])?|=(\\\\*[\"'])?|(\\\\*[\"'])?[[:space:]]*,[[:space:]]*\\\\*[\"'])?//"
  } | tr ';, ' '\n\n\n' | grep -E '^[^=]*=' | grep -Eiv '^(path|domain|expires|max-age|samesite|secure|httponly|partitioned|priority)=' |
    sed -E 's/^[^=]*=//' | grep -Ex '[A-Za-z0-9._~+/=%-]{8,}' | grep -E '[0-9]' | grep -E '[A-Za-z]'
  return 0
)
secret_lines() (
  LC_ALL=C
  export LC_ALL
  secret_held "$1" && return 0
  SECRET_TEXT="$1"
  case "$1" in
    *'\u00'* | *'\/'* | *'\n'* | *'\r'* | *'\t'* | *$SECRET_HIGH*) SECRET_TEXT="$(secret_decoded "$1")" || return 0 ;;
  esac
  printf '%s' "$SECRET_TEXT" | grep -Eq -- "$SECRET_ERE" && return 0
  printf '%s' "$SECRET_TEXT" | grep -Eiq -- "$SECRET_SIGNED" && return 0
  # The password of a URL's userinfo, unless it is a placeholder, read as a whole shape: ${NAME}, $NAME in upper case
  # letters, digits and underscores, <...>, a template in double braces, a run of *, [REDACTED], or one of the words in any letter case (its
  # scheme read from the start of its run, once; its slashes escaped or not)
  printf '%s' "$SECRET_TEXT" | grep -Eo -- '(^|[^A-Za-z0-9+.-])[0-9+.-]*[A-Za-z][A-Za-z0-9+.-]*:(\\*/){2}[^[:space:]/:@]*:[^[:space:]/@]+@' |
    sed -E 's#^.*/[^:]*:##; s#@$##' | grep -Ev -- '^(\$\{[A-Za-z_][A-Za-z0-9_]*\}|\$[A-Z_][A-Z0-9_]*|<[^<>]+>|\{\{.*\}\}|\*+|\[REDACTED\])$' |
    grep -Eivq -- '^(password|passwd|pwd|pass|secret|token)$' && return 0
  # The rules that read a quoted value, or a value out of a match
  secret_values "$1" | grep -q .
)
secret_in() (
  secret_lines "$1" && return 0
  SECRET_FOLDED="$(printf '%s' "$1" | LC_ALL=C tr '\n\r' '  ')" || return 0
  [ "$SECRET_FOLDED" != "$1" ] && SECRET_FOLDED_PASS=1 secret_lines "$SECRET_FOLDED"
)
# END secret-scan
