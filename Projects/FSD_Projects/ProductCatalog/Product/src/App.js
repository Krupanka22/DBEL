import Home from './Component/Home';
import Products from './Component/Products';
import {BrowserRouter,Routes,Route} from 'react-router-dom'

export default function App() {
  return (
    <>
  <BrowserRouter>
  <Routes>
  <Route path="/" element={<Home/>}/>
  <Route path="/products" element={<Products/>}/>
  </Routes>
  </BrowserRouter>

    </>
  )
}