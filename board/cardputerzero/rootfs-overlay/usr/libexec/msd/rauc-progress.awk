NR > seen && /^[ ]*[0-9]+% / {
	percent=$1
	value=percent+0
	if (value < maximum) next
	maximum=value
	message=$0
	sub(/^[ ]*[0-9]+% /, "", message)
	translated="RAUC処理"
	if (message ~ /[Cc]heck|[Vv]erif/) translated="検査"
	if (message ~ /[Mm]ount/) translated="bundleのmount"
	if (message ~ /[Dd]etermin/) translated="更新対象の判定"
	if (message ~ /[Ii]ndex/) translated="indexの処理"
	if (message ~ /[Cc]opy|[Uu]pdat|[Ww]rit/) translated="非実行slotの更新"
	if (message ~ /[Ii]nstall/) translated="install"
	printf "%s: %s / %s: %s; %s\n", message, percent, translated, percent, safety
	fflush()
}
END {
	if (state != "") print NR, maximum+0 > state
}
