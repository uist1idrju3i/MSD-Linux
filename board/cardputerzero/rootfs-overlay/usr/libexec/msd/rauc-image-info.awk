function fail() {
	print "rauc-readback: invalid image JSON / JSONエラー" > "/dev/stderr"
	exit 1
}
function space() {
	while (substr(input, pos, 1) ~ /^[ \t\r\n]$/) pos++
}
function hex4(    s, i, n, c) {
	s=substr(input, pos, 4)
	if (length(s) != 4 || s ~ /[^0-9a-fA-F]/) fail()
	for (i=1; i<=4; i++) {
		c=index("0123456789abcdef", tolower(substr(s, i, 1)))-1
		n=n*16+c
	}
	pos+=4
	return n
}
function utf8(n) {
	if (n < 128) return sprintf("%c", n)
	if (n < 2048) return sprintf("%c%c", 192+int(n/64), 128+n%64)
	if (n < 65536) return sprintf("%c%c%c", 224+int(n/4096), 128+int(n/64)%64, 128+n%64)
	return sprintf("%c%c%c%c", 240+int(n/262144), 128+int(n/4096)%64, 128+int(n/64)%64, 128+n%64)
}
function raw_utf8(c,    n, count, minimum, i, b, byte) {
	n=ordinal[c]
	if (n >= 194 && n <= 223) { n-=192; count=1; minimum=128 }
	else if (n >= 224 && n <= 239) { n-=224; count=2; minimum=2048 }
	else if (n >= 240 && n <= 244) { n-=240; count=3; minimum=65536 }
	else fail()
	for (i=0; i<count; i++) {
		b=substr(input, pos++, 1)
		byte=ordinal[b]
		if (byte < 128 || byte > 191) fail()
		n=n*64+byte-128
		c=c b
	}
	if (n < minimum || n > 1114111 || (n >= 55296 && n <= 57343)) fail()
	return c
}
function string(    result, c, e, n, low) {
	if (substr(input, pos++, 1) != "\"") fail()
	while (pos <= length(input)) {
		c=substr(input, pos++, 1)
		if (c == "\"") return result
		if (c ~ /[[:cntrl:]]/) fail()
		if (c == "\\") {
			e=substr(input, pos++, 1)
			if (e == "\"" || e == "\\" || e == "/") c=e
			else if (e == "b") c=sprintf("%c", 8)
			else if (e == "f") c=sprintf("%c", 12)
			else if (e == "n") c="\n"
			else if (e == "r") c="\r"
			else if (e == "t") c="\t"
			else if (e == "u") {
				n=hex4()
				if (n >= 55296 && n <= 56319) {
					if (substr(input, pos, 2) != "\\u") fail()
					pos+=2
					low=hex4()
					if (low < 56320 || low > 57343) fail()
					n=65536+(n-55296)*1024+low-56320
				} else if (n >= 56320 && n <= 57343) fail()
				c=utf8(n)
			} else fail()
		} else if (ordinal[c] >= 128) c=raw_utf8(c)
		result=result c
	}
	fail()
}
function object(role, depth,    id, key, child, count, c) {
	id=++objects
	pos++
	space()
	if (substr(input, pos, 1) != "}") {
		while (1) {
			key=string()
			if (seen[id SUBSEP key]++) fail()
			count++
			space()
			if (substr(input, pos++, 1) != ":") fail()
			child=""
			if (role == "root" && key == "images") { child="images"; images++ }
			if (role == "root" && key == "version" && output == "version") {
				child="version"; versions++
			}
			if (role == "root" && key == "hash" && output == "manifest-hash") {
				child="manifest-hash"; manifests++
			}
			if (role == "entry") {
				if (key != "boot" && key != "rootfs") fail()
				child=key
				if (++classes[key] != 1) fail()
			}
			if (role == "boot" || role == "rootfs") {
				if (key == "size" || key == "checksum") child=role "." key
			}
			value(child, depth+1)
			space()
			c=substr(input, pos++, 1)
			if (c == "}") break
			if (c != ",") fail()
			space()
		}
	} else pos++
	if (role == "entry" && count != 1) fail()
	kind="object"
}
function array(role, depth,    child, count, c) {
	pos++
	space()
	child=role == "images" ? "entry" : ""
	if (substr(input, pos, 1) != "]") {
		while (1) {
			value(child, depth+1)
			count++
			space()
			c=substr(input, pos++, 1)
			if (c == "]") break
			if (c != ",") fail()
			space()
		}
	} else pos++
	if (role == "images" && count != 2) fail()
	kind="array"
}
function value(role, depth,    c, tail, name, limit) {
	if (depth > 32) fail()
	space()
	c=substr(input, pos, 1)
	if ((role == "root" || role == "entry" || role == "boot" || role == "rootfs") && c != "{") fail()
	if (role == "images" && c != "[") fail()
	if (c == "{") object(role, depth)
	else if (c == "[") array(role, depth)
	else if (c == "\"") { scalar=string(); kind="string" }
	else {
		tail=substr(input, pos)
		if (match(tail, /^-?(0|[1-9][0-9]*)([.][0-9]+)?([eE][+-]?[0-9]+)?/)) kind="number"
		else if (match(tail, /^(true|false|null)/)) kind="literal"
		else fail()
		scalar=substr(tail, 1, RLENGTH)
		pos+=RLENGTH
	}
	if (role ~ /^(boot|rootfs)[.]size$/) {
		name=substr(role, 1, index(role, ".")-1)
		limit=name == "boot" ? 67108864 : 268435456
		if (kind != "number" || scalar !~ /^[1-9][0-9]*$/ || length(scalar) > 9 || scalar+0 > limit) fail()
		sizes[name]=scalar
	}
	if (role ~ /^(boot|rootfs)[.]checksum$/) {
		name=substr(role, 1, index(role, ".")-1)
		if (kind != "string" || length(scalar) != 64 || scalar ~ /[^0-9a-fA-F]/) fail()
		hashes[name]=tolower(scalar)
	}
	if (role == "version") {
		if (kind != "string" || scalar !~ /^[1-9][0-9]*$/) fail()
		version=scalar
	}
	if (role == "manifest-hash") {
		if (kind != "string" || length(scalar) != 64 || scalar ~ /[^0-9a-f]/) fail()
		manifest=scalar
	}
}
BEGIN { for (i=0; i<256; i++) ordinal[sprintf("%c", i)]=i }
{ input=input $0 "\n" }
END {
	if (input == "") fail()
	pos=1
	value("root", 0)
	space()
	if (pos <= length(input) || images != 1 || classes["boot"] != 1 || classes["rootfs"] != 1 ||
	    sizes["boot"] == "" || sizes["rootfs"] == "" || hashes["boot"] == "" || hashes["rootfs"] == "") fail()
	if (output == "version") {
		if (versions != 1 || version == "") fail()
		print version
	} else if (output == "manifest-hash") {
		if (manifests != 1 || manifest == "") fail()
		print manifest
	} else {
		print "boot", sizes["boot"], hashes["boot"]
		print "rootfs", sizes["rootfs"], hashes["rootfs"]
	}
}
