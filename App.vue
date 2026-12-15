<script>
	export default {
		onLaunch: function() {
			console.log('App Launch')
		},
		onShow: function() {
			console.log('App Show')
		},
		onHide: function() {
			console.log('App Hide')
		}
	}
</script>

<style>
	/*每个页面公共css */
	/* #ifdef H5 */
	:root {
		--h5-web-zoom: 1;
		--h5-viewport-height: 100vh;
	}

	@media (min-width: 761px) {
		:root {
			--h5-web-zoom: 1.1;
			--h5-viewport-height: calc(100vh / 1.1);
		}
	}

	@media (min-width: 1101px) {
		:root {
			--h5-web-zoom: 1.18;
			--h5-viewport-height: calc(100vh / 1.18);
		}
	}

	html {
		zoom: var(--h5-web-zoom);
	}
	/* #endif */
</style>
