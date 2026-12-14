"""Primitive types and precedence for brace-language parsing."""


T={'c':{'int64_t':'int','double':'float','_Bool':'bool','bool':'bool'},'cpp':{'int64_t':'int','double':'float','bool':'bool'},'java':{'int':'int32','long':'int','double':'float','boolean':'bool','String':'str'},'rust':{'i64':'int','f64':'float','bool':'bool'}}


OPS={'||':(10,'or'),'&&':(20,'and'),'==':(30,'=='),'!=':(30,'!='),'<':(40,'<'),'>':(40,'>'),'<=':(40,'<='),'>=':(40,'>='),'+':(60,'+'),'-':(60,'-'),'*':(70,'*'),'/':(70,'/'),'%':(70,'%')}
