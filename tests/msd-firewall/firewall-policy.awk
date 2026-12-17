{
	gsub(/^[ \t]+|[ \t]+$/, "")
}
/^table / {
	tables++
	if ($0 != "table inet msd_firewall {") bad = 1
}
/^chain / {
	chains++
	chain = $2
	if (chain != "input" && chain != "forward" && chain != "output") bad = 1
}
/^type / {
	policies++
	expected = chain == "output" ? "accept" : "drop"
	if ($0 !~ ("^type filter hook " chain " priority (filter|0); policy " expected ";$")) bad = 1
	seen[chain]++
}
END {
	exit !(tables == 1 && chains == 3 && policies == 3 &&
	       seen["input"] == 1 && seen["forward"] == 1 && seen["output"] == 1 && !bad)
}
