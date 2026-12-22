.pragma library
// One service, one widget per monitor: the service registers here and the
// widgets follow it, whichever loads first.

var service = null
var listeners = []

function register(next) {
  service = next
  listeners.forEach(function(listener) { listener(service) })
}

function unregister(old) {
  if (service === old) register(null)
}

function subscribe(listener) {
  listeners.push(listener)
  listener(service)
}

function unsubscribe(listener) {
  listeners = listeners.filter(function(other) { return other !== listener })
}
