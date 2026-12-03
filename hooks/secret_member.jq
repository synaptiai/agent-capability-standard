# BEGIN secret-member (source: hooks/secret_member.jq; tests/test_skill_hooks.py keeps every copy equal)
# acs_held(false): whether JSON data holds, in a member named for a
# credential, a value redaction replaces that is not a placeholder: the rule
# the SDK redactor applies to data (grounded_agency/state/redaction.py,
# _secret_member_value; STANDARD 1.2.0 §6.7). A member is secret when its
# name ends in a credential name, or in the plural of one other than bare
# token and key (secrets, api_keys; not tokens, max_tokens or keys), or
# names a header that carries one (Authorization, Cookie), when it is the
# value of a name/value pair whose name is such a name ({"name":
# "Authorization", "value": ...}), the second of a [name, value] tuple, or
# inside a secret member. Its value counts when it is a number, or a string
# of 4 or more characters other than [REDACTED] that is not a placeholder
# (<...>, ${...}, ****, password, token, ...). The credentials option of
# fetch holding one of its modes (a member, pair or tuple named credentials, in
# any letter case, whose value is include, same-origin or omit, exactly) is
# not a secret, unless it is inside another secret member. In a list, a
# string that follows an option named for a credential (--password,
# --api-key, --db-token, in any letter case: acs_credential_flag) is a
# value of a secret member too.
# acs_flag_pairs: each flag of a list in the data that a string follows,
# read with that string as one text, "<flag> <next>", for the text scan
# (secret_lines): the flags the option rules of the scan read (-u, -U, --user,
# --proxy-user, -b and --cookie as written, and an option named for a
# credential, --password or --db-token, in any letter case), each a whole
# item, as the SDK reads them (_list_flag).
# Names are compared in ASCII lower case, as the SDK compares them (re.ASCII,
# IGNORECASE), with string functions: jq compiles a regular expression at
# each test, about 0.4 ms a member, so a record of 1 MB took 22 s. A name
# outside ASCII (utf8bytelength differs from length) is also tested with
# Unicode case folding, so this rule finds a name the SDK does not in rare
# spellings, never the reverse; a placeholder is matched in ASCII only, so
# no rare spelling hides a value. A copy sits in a single-quoted shell
# string, so this text holds no single quote.
def acs_option_names: ["password", "passwd", "passphrase", "pwd", "secret", "secret_key", "secret-key", "secretkey", "token", "api_key", "api-key", "apikey", "access_key", "access-key", "accesskey", "client_secret", "client-secret", "clientsecret", "private_key", "private-key", "privatekey", "account_key", "account-key", "accountkey", "signing_key", "signing-key", "signingkey", "encryption_key", "encryption-key", "encryptionkey", "hmac_key", "hmac-key", "hmackey", "master_key", "master-key", "masterkey", "credential"];
def acs_names: acs_option_names + ["passwords", "passwds", "passphrases", "secrets", "credentials", "secret_keys", "secret-keys", "secretkeys", "api_keys", "api-keys", "apikeys", "access_keys", "access-keys", "accesskeys", "private_keys", "private-keys", "privatekeys", "account_keys", "account-keys", "accountkeys", "signing_keys", "signing-keys", "signingkeys", "encryption_keys", "encryption-keys", "encryptionkeys", "hmac_keys", "hmac-keys", "hmackeys", "master_keys", "master-keys", "masterkeys", "authorization", "cookie", "cookies"];
def acs_name: (ascii_downcase as $n | any(acs_names[]; . as $s | $n | endswith($s)))
  or (utf8bytelength != length and test("\\A[\\s\\S]*(password|passwd|passphrase|pwd|secret|secret[_-]?key|token|api[_-]?key|access[_-]?key|client[_-]?secret|private[_-]?key|account[_-]?key|signing[_-]?key|encryption[_-]?key|hmac[_-]?key|master[_-]?key|credential|(password|passwd|passphrase|secret|credential|(secret|api|access|private|account|signing|encryption|hmac|master)[_-]?key)s|authorization|cookies?)\\z"; "i"));
def acs_is($words): (ascii_downcase | IN($words[])) or (utf8bytelength != length and test("\\A(" + ($words | join("|")) + ")\\z"; "i"));
def acs_scalar: (type == "string" and length >= 4 and . != "[REDACTED]") or type == "number";
def acs_placeholder: type == "string"
  and (test("\\A(\\$\\{[A-Za-z_][A-Za-z0-9_]*\\}|\\$[A-Z_][A-Z0-9_]*|<[^<>\\r\\n]+>|\\{\\{[^\\r\\n]*\\}\\}|\\*+|\\[REDACTED\\])\\z")
       or (ascii_downcase | IN("password", "passwd", "pwd", "pass", "secret", "token")));
def acs_option_prefix: explode | length == 0
  or ((.[0] | IN(45, 95) | not) and (.[-1] | IN(45, 95))
      and all(.[]; (. >= 48 and . <= 57) or (. >= 97 and . <= 122) or . == 45 or . == 95)
      and (. as $c | all(range(1; length); ($c[.] | IN(45, 95)) and ($c[. - 1] | IN(45, 95)) | not)));
def acs_credential_flag: type == "string" and startswith("--") and (.[2:] | ascii_downcase | . as $s
  | any(acs_option_names[]; . as $n | ($s | endswith($n)) and ($s[0:($s | length) - ($n | length)] | acs_option_prefix)));
def acs_fetch($v): ascii_downcase == "credentials" and ($v | type == "string" and IN("include", "same-origin", "omit"));
def acs_held($secret):
  if $secret and acs_scalar then (acs_placeholder | not)
  elif type == "object" then
    (if $secret then [] else [to_entries[] | select(.key | acs_is(["name", "key", "header"])) | .value | select(type == "string" and acs_name)] end) as $pair
    | any(to_entries[]; .key as $k | .value as $v | $v | acs_held($secret
        or (if $k | acs_name then ($k | acs_fetch($v) | not)
            else (($pair | length) > 0 and ($k | acs_is(["value"])) and (all($pair[]; acs_fetch($v)) | not)) end)))
  elif type == "array" then
    . as $a | (($secret | not) and length == 2 and (.[0] | type == "string" and acs_name) and (.[0] | acs_fetch($a[1]) | not)) as $tuple
    | any(to_entries[]; .key as $i | .value | acs_held($secret or ($tuple and $i == 1)
        or ($i > 0 and type == "string" and ($a[$i - 1] | acs_credential_flag))))
  else false end;
def acs_flag: type == "string" and (IN("-u", "-U", "--user", "--proxy-user", "-b", "--cookie") or acs_credential_flag);
def acs_flag_pairs: .. | arrays | . as $a | range(0; length - 1)
  | select(($a[.] | acs_flag) and ($a[. + 1] | type == "string")) | $a[.] + " " + $a[. + 1];
# END secret-member
