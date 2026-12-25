function caesar(text, shift) {
  let out = "";
  for (const ch of text) {
    const code = ch.charCodeAt(0);
    if (code >= 97 && code <= 122) {
      out += String.fromCharCode(((code - 97 + shift) % 26) + 97);
    } else {
      out += ch;
    }
  }
  return out;
}

function isPalindrome(s) {
  let i = 0;
  let j = s.length - 1;
  while (i < j) {
    if (s[i] !== s[j]) return false;
    i++;
    j--;
  }
  return true;
}

const words = ["level", "hello", "noon", "world"];
for (const w of words) {
  console.log(w, isPalindrome(w), caesar(w, 3));
}
const longest = words.reduce((a, b) => (b.length > a.length ? b : a), "");
console.log(longest.toUpperCase(), words.indexOf("noon"), words.slice(1, 3).join("+"));
const n = 12345.678;
console.log(n.toFixed(1), Math.floor(n / 7), parseInt("42", 10) + 1);
