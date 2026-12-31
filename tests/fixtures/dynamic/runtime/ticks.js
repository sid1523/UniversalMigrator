process.nextTick(function () { console.log("n1"); process.nextTick(function () { console.log("n2"); }); Promise.resolve().then(function () { console.log("p3"); }); });
Promise.resolve().then(function () { console.log("p1"); process.nextTick(function () { console.log("n4"); }); }).then(function () { console.log("p2"); });
queueMicrotask(function () { console.log("q"); }); setTimeout(function () { console.log("t"); Promise.resolve().then(function () { console.log("tp"); }); process.nextTick(function () { console.log("tn"); }); }, 1);
