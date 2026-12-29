// Runs inside a deck rendered with Marp's `bare` template, and writes to the page's title what does not fit its slide.
addEventListener('load', async () => {
	await document.fonts.ready;
	const problems = [];
	document.querySelectorAll('section').forEach((slide, index) => {
		const frame = slide.getBoundingClientRect();
		const scale = frame.width / slide.offsetWidth;
		for (const part of slide.querySelectorAll('*:not(footer)')) {
			const box = part.getBoundingClientRect();
			const over = Math.round(Math.max(box.bottom - (frame.bottom - 16 * scale), box.right - (frame.right - 40 * scale)) / scale);
			if (over > 0) problems.push(`slide ${index + 1}: <${part.localName}> ends ${over} px too far`);
		}
		for (const code of slide.querySelectorAll('pre')) {
			if (code.scrollWidth > code.clientWidth) problems.push(`slide ${index + 1}: a line of code is cut off`);
			if (code.scrollHeight > code.clientHeight + 1) problems.push(`slide ${index + 1}: the last lines of code are cut off`);
		}
		for (const image of slide.querySelectorAll('img')) {
			if (image.naturalWidth === 0) problems.push(`slide ${index + 1}: ${image.getAttribute('src')} did not load`);
		}
	});
	document.title = `overflow: ${[...new Set(problems)].join('; ') || 'none'}`;
});
